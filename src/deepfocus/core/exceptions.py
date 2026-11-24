class DomainError(Exception):
    code = "INTERNAL"   #错误码，返回给前端
    http_status = 500   #对应的HTTP状态码
    def __init__(self,message:str):
        super().__init__(message)  # 调用父类的构造方法, 传递错误信息
        self.message = message

class SpaceExists(DomainError):
    code = "SPACE_EXISTS"
    http_status = 409

class SpaceNotFound(DomainError):
    code = "SPACE_NOT_FOUND"
    http_status = 404

class ConversationNotFound(DomainError):
    code = "CONVERSATION_NOT_FOUND"
    http_status = 404

class InvalidInput(DomainError):
    code = "INVALID_INPUT"
    http_status = 422


class UnsupportedFormat(DomainError):
    """上传的文件类型不在白名单（.md / .pdf / .docx / .pptx）。"""

    code = "UNSUPPORTED_FORMAT"
    http_status = 400


class FileTooLarge(DomainError):
    """上传文件超过大小限制。"""

    code = "FILE_TOO_LARGE"
    http_status = 413


class ParseFailed(DomainError):
    """文件能读但解析不出文字（扫描版 PDF 没有文字层）。"""

    code = "PARSE_FAILED"
    http_status = 400


class UpstreamError(DomainError):
    """依赖的外部服务（LLM / embedding API）异常、超时或额度耗尽。

    502 而不是 500：告诉调用方"不是本服务崩了，是它依赖的第三方出问题了"，
    排查方向完全不同（查额度/网络 vs 查自己的代码）。
    """

    code = "UPSTREAM_ERROR"
    http_status = 502

class DocumentNotFound(DomainError):
    code = "DOCUMENT_NOT_FOUND"
    http_status = 404

class Unauthorized(DomainError):
    code = "UNAUTHORIZED"
    http_status = 401

class InvalidCredentials(DomainError):
    code = "INVALID_CREDENTIALS"
    http_status = 401

class Forbidden(DomainError):
    code = "FORBIDDEN"
    http_status = 403


class UsernameExists(DomainError):
    """注册时用户名已被占用。

    409 而不是 400：这是个「冲突」，语义是「你的请求本身没问题，
    只是撞上了服务器现有状态」——和 400「请求有毛病」不是一回事。

    ⚠️ 同名并发注册时，主动查重可能双双通过，后到的会撞唯一约束 →
    由 IntegrityError 处理器变成 409 CONFLICT。两种 409 来源不同，
    但对前端是同一件事：用户名不可用。
    """

    code = "USERNAME_EXISTS"
    http_status = 409
