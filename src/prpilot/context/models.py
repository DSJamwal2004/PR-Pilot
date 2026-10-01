from pydantic import BaseModel, Field


class SearchResult(BaseModel):
    file_path: str
    line_number: int
    content: str


class Symbol(BaseModel):
    name: str
    kind: str  # "class", "function", "method"
    start_line: int
    end_line: int
    signature: str
    docstring: str | None = None
    methods: list["Symbol"] = Field(default_factory=list)


class PackedContext(BaseModel):
    content: str
    tokens_estimated: int
