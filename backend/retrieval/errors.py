class RetrievalError(RuntimeError):
    """A source-level retrieval failure safe to report without response contents."""

    def __init__(self, error_type: str) -> None:
        self.error_type = error_type
        super().__init__(f"Retrieval failed ({error_type})")
