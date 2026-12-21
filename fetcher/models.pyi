from typing import Literal

type Status = Literal["preprocessing", "running", "postprocessing", "finished", "error"]
type FileType = Literal["artifact", "output", "log"]
