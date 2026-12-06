import re
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def normalize_email(value: str) -> str:
    email = value.strip().lower()
    if len(email) > 254 or email.count("@") != 1:
        raise ValueError("Invalid email address")
    local, domain = email.rsplit("@", 1)
    if (
        domain not in {"pku.edu.cn", "stu.pku.edu.cn"}
        or not local
        or local.startswith(".")
        or local.endswith(".")
        or ".." in local
        or re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+", local) is None
    ):
        raise ValueError("Invalid email address")
    return email


class EmailRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return normalize_email(value)


class RegistrationRequest(EmailRequest):
    code: str = Field(pattern=r"^\d{6}$")
    password: str = Field(min_length=10, max_length=128)


class LoginRequest(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)
    remember: bool = False

    @model_validator(mode="after")
    def validate_credentials(self) -> "LoginRequest":
        if not self.email.strip() and not self.password:
            self.email = ""
            return self
        self.email = normalize_email(self.email)
        if not self.password:
            raise ValueError("Password is required")
        return self


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str


class SessionResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserResponse


class AccountDeletionRequest(BaseModel):
    """注销账号的二次确认凭据。"""

    password: str = Field(min_length=1, max_length=128)


class PasswordChangeRequest(BaseModel):
    """修改密码：当前密码二次确认，新密码沿用注册强度规则。"""

    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=10, max_length=128)

    @model_validator(mode="after")
    def validate_change(self) -> "PasswordChangeRequest":
        if self.current_password == self.new_password:
            raise ValueError("New password must differ from the current password")
        return self


class PasswordResetRequest(EmailRequest):
    """忘记密码：邮箱验证码通过后设置新密码，目标账户只由邮箱确定。"""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(pattern=r"^\d{6}$")
    new_password: str = Field(min_length=10, max_length=128)
