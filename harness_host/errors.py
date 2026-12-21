class HostError(Exception):
    """稳定业务错误码、用户可见说明及 HTTP 状态。"""

    def __init__(self, code, detail, status=400):
        super().__init__(detail)
        self.code = code
        self.status = status
