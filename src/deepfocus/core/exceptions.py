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