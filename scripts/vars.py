import os
import tomllib


def get_package_name() -> str:
    with open("pyproject.toml", "rb") as file:
        pyproject_data = tomllib.load(file)
    pkg_name = pyproject_data["project"]["name"]
    assert isinstance(pkg_name, str)
    return pkg_name


def get_git_branch() -> str:
    return os.popen("git branch --show-current").read().strip()
