class TeleSearchError(Exception):
    """A problem we can explain to the person using the app.

    `message` is shown on the page. `code` lets the page offer the right next
    step, such as a link to the setup page.
    """

    def __init__(self, message: str, code: str = "error"):
        super().__init__(message)
        self.message = message
        self.code = code

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}
