import itertools
import os
import shutil
import time
from pathlib import Path
from typing import cast

import docker
import docker.models
import docker.models.containers
import dotenv
from loguru import logger
from requests.exceptions import HTTPError, RequestException

from fetcher import api, info, io, status
from fetcher.docker import manager


def main(max_iters: int | None = None) -> None:
    dotenv.load_dotenv(override=True)

    TIMEOUT_JOB = int(os.getenv("TIMEOUT_JOB", "10"))
    TIMEOUT_STATUS = int(os.getenv("TIMEOUT_STATUS", "10"))

    path_host_base = Path(
        os.getenv("PATH_HOST_BASE", "~/temp/decode_cloud/mounts")
    ).expanduser()
    # if running inside of a container, the container path to which path_host_base is mounted
    env_path_base = os.getenv("PATH_BASE")
    path_base = Path(env_path_base) if env_path_base else path_host_base

    access_info = api.token.get_access_info(os.environ["API_URL"])["cognito"]
    api_worker = api.worker.API(
        os.environ["API_URL"],
        api.token.AccessTokenAuth(
            client_id=access_info["client_id"],
            region=access_info["region"],
            username=os.environ["USERNAME"],
            password=os.environ["PASSWORD"],
        ),
    )
    worker_info = info.sys.collect()

    iters = 0
    while max_iters is None or iters < max_iters:
        iters += 1
        container = None
        job_id = None
        path_job = None
        pinger: status.pinger.ParallelPinger | status.pinger.SerialPinger | None = None

        try:
            gpu = next(iter(worker_info.gpus.values()), None)
            jobs = api_worker.fetch_jobs(
                limit=1,
                cpu_cores=worker_info.sys.cores,
                memory=worker_info.sys.memory,
                gpu_model=gpu.model if gpu else None,
                gpu_memory=gpu.memory if gpu else None,
            )

            if len(jobs) == 0:
                logger.info(f"No job found. Sleeping for {TIMEOUT_JOB} seconds.")
                time.sleep(TIMEOUT_JOB)
                continue

            if len(jobs) >= 2:
                raise ValueError(f"Expected only one job, got {len(jobs)}")

            job_id, job = jobs.popitem()
            logger.info(f"Pulled job {job_id}.")
            api_job = api.worker.JobAPI(job_id, api_worker)

            pinger = status.pinger.ParallelPinger(
                ping=status.status.ConstantStatus(
                    status="preprocessing", ping=api_job.ping
                ).ping,
                timeout=TIMEOUT_STATUS,
            )
            pinger.start()
            logger.info(f"Preprocessing job {job_id}")

            path_job = path_base / job_id
            path_job.mkdir(mode=path_base.stat().st_mode, parents=True, exist_ok=True)

            handler = job.handler
            files_up = (
                [
                    io.files.PathAPIUp(path_job / p, f_type, path_job, api_job)
                    for f_type, p in handler.files_up.items()
                ]
                if handler.files_up
                else []
            )
            files_down = (
                [
                    io.files.PathAPIDown(path_job / p, p_id, api_job)
                    for p, p_id in handler.files_down.items()
                ]
                if handler.files_down
                else []
            )

            [p.get() for p in files_down]
            [p.mkdir(exist_ok=True, parents=True) for p in files_up]

            # here we need the paths on the host, we can not do this recursively
            path_mnt = path_host_base / path_job.relative_to(path_base)
            mounts = [
                docker.types.Mount(
                    "/files",
                    str(path_mnt),
                    type="bind",
                    read_only=False,
                ),
            ]
            docker_manager = manager.Manager(image=job.handler.image_url)
            kwargs_gpu = (
                {
                    "device_requests": [
                        docker.types.DeviceRequest(
                            device_ids=list(worker_info.gpus),
                            capabilities=[["gpu"]],
                        )
                    ],
                }
                if worker_info.gpus
                else {}
            )
            container = cast(
                docker.models.containers.Container,
                docker_manager.auto_run(
                    command=job.app.cmd,
                    environment=job.app.env,
                    mounts=mounts,
                    detach=True,
                    ipc_mode="host",
                    # run as invoking user so that file permissions match
                    user=f"{os.getuid()}:{os.getgid()}",
                    **kwargs_gpu,
                ),
            )

            pinger.stop()

            # get and keep updating its status
            pinger = status.pinger.SerialPinger(
                ping=status.status.DockerStatus(container, ping=api_job.ping).ping,
                timeout=TIMEOUT_STATUS,
            )
            logger.info(f"Running job {job_id}")
            pinger.start()
            pinger.stop()
            res = container.wait()
            logger.info(f"Job {job_id} finished with exit code {res['StatusCode']}")
            logger.info(f"Postprocessing job {job_id}")

            # upload result
            pinger = status.pinger.ParallelPinger(
                ping=status.status.ConstantStatus(
                    status="postprocessing", ping=api_job.ping
                ).ping,
                timeout=TIMEOUT_STATUS,
            )
            pinger.start()
            p_upload = itertools.chain(*[p.rglob("*") for p in files_up])
            [p.push() for p in p_upload if p.is_file()]
            pinger.stop()

            if res["StatusCode"] == 0:
                api_job.ping(status="finished", exit_code=0, body="")
            else:
                logs = str(container.logs())
                logs = f"Logs:\n{logs[-1000:]}"
                api_job.ping(status="error", exit_code=res["StatusCode"], body=logs)

        except HTTPError as e:
            if e.response is not None and e.response.status_code == 404:
                logger.warning(
                    f"Job {job_id} not found; it was probably deleted by the user."
                )
                if container and container.status == "running":
                    container.kill()
            else:
                raise

        except RequestException as e:
            logger.warning(
                f"API unavailable ({type(e).__name__}): {e}. "
                f"Retrying in {TIMEOUT_JOB} seconds."
            )
            time.sleep(TIMEOUT_JOB)

        finally:
            if pinger:
                pinger.stop()
            # Clean up resources after successful job run AND upload
            if job_id:
                logger.info(f"Cleaning up job {job_id}")

                # Clean up Docker container
                if container:
                    try:
                        container.reload()
                        if container.status == "running":
                            logger.info(f"Stopping running container for job {job_id}")
                            container.stop()
                    except Exception as e:  # noqa: BLE001 - cleanup must not mask job results
                        logger.warning(
                            f"Failed to stop container for job {job_id}: {e}"
                        )

                    try:
                        logger.info(f"Removing container for job {job_id}")
                        container.remove()
                    except Exception as e:  # noqa: BLE001 - cleanup must not mask job results
                        logger.warning(
                            f"Failed to remove container for job {job_id}: {e}"
                        )

                # Clean up job directory
                if path_job and path_job.exists():
                    try:
                        logger.info(f"Removing job directory {path_job}")
                        shutil.rmtree(path_job)
                    except Exception as e:  # noqa: BLE001 - cleanup must not mask job results
                        logger.warning(
                            f"Failed to clean up job directory {path_job}: {e}"
                        )

                logger.info(f"Job {job_id} cleanup completed")


if __name__ == "__main__":
    main()
