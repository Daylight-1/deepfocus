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

class MemoryNotFound(DomainError):
    """记忆不存在，或不属于当前用户（两种情况对外一致）。"""

    code = "MEMORY_NOT_FOUND"
    http_status = 404


class SettingInvalid(DomainError):
    """设置项不合法（Key 校验失败 / base_url 格式错）。"""

    code = "SETTING_INVALID"
    http_status = 400


class SubjectNotFound(DomainError):
    """科目不存在，或不属于当前用户。"""

    code = "SUBJECT_NOT_FOUND"
    http_status = 404


class QuestionNotFound(DomainError):
    """题目不存在，或不属于当前用户（两种情况对外一致，不泄露存在性）。"""

    code = "QUESTION_NOT_FOUND"
    http_status = 404


class MistakeNotFound(DomainError):
    """错题记录不存在，或不属于当前用户。"""

    code = "MISTAKE_NOT_FOUND"
    http_status = 404


class InsufficientMaterial(DomainError):
    """出题素材不够（该科目还没有可用的笔记片段）。"""

    code = "INSUFFICIENT_MATERIAL"
    http_status = 400


class DocumentNotFound(DomainError):
    code = "DOCUMENT_NOT_FOUND"
    http_status = 404


class PlanNotFound(DomainError):
    """计划不存在，或不属于当前用户（两种情况对外一致，不泄露存在性）。"""

    code = "PLAN_NOT_FOUND"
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


# ---------------- 工具层（Agent）错误 ----------------
# 这些错误的**第一去向是模型**，不是前端：工具箱把它们转成三态返回
# （status=degraded / denied + error.code），模型据此决定是换个说法再查、
# 还是老实告诉用户"查不到"。
#
# 但仍然继承 DomainError，因为 code 必须只有一处定义（docs/AGENT.md §3.0 现在只是指针）。
# http_status 照给：万一真有异常漏到接口层，返回一个有意义的码比 500 好排查
# （502 = 上游挂了、503 = 库连不上、422 = 参数不合法）。


class ToolError(DomainError):
    """工具层错误基类：主要回灌给模型，不直接暴露 HTTP。"""

    code = "TOOL_ERROR"
    http_status = 502


class ToolArgsInvalid(ToolError):
    """工具参数不合法（越界、id 不属于当前用户、必填缺失）。重试无意义。"""

    code = "TOOL_ARGS_INVALID"
    http_status = 422


class ReadOnlyMode(ToolError):
    """只读模式（评测/演示）禁止写操作。不是参数错误，重试也没用。"""

    code = "READ_ONLY"
    http_status = 403


class RetrievalDegraded(ToolError):
    """检索本身挂了（embedding 超时、精排 429）。可以重试一次。"""

    code = "RETRIEVAL_DEGRADED"
    http_status = 502


class DbUnavailable(ToolError):
    """数据库不可用（连接池耗尽、查询报错）。"""

    code = "DB_UNAVAILABLE"
    http_status = 503


class PlanConflict(ToolError):
    """计划状态冲突（同一 thread 重复 approve）。"""

    code = "PLAN_CONFLICT"
    http_status = 409


class ToolDisabled(ToolError):
    """该工具在当前模式下不可用（如 chat 模式不许写计划）。"""

    code = "TOOL_DISABLED"
    http_status = 403


class SkillNotFound(ToolError):
    """技能不存在（名字拼错 / 没装）。**不许静默回落到全量工具**：用户以为技能生效了才最坑。"""

    code = "SKILL_NOT_FOUND"
    http_status = 404


class SkillInvalid(ToolError):
    """技能文件存在但加载失败（frontmatter 缺字段、name 与目录不一致、正文为空）。"""

    code = "SKILL_INVALID"
    http_status = 422


class UserCancelled(ToolError):
    """用户在中断确认里选择了"不"（如取消删除计划）。

    不是错误，是正常分支：模型应该把它当"用户改主意了"，换方案而不是重试。
    """

    code = "USER_CANCELLED"
    http_status = 400
