from typing import Literal
from pydantic import BaseModel, Field, model_validator
from app.i18n import t
from app.models import AccountStatus, BackupStatus, DriveConfigMode, SyncPolicy


class AccountCreate(BaseModel):
    apple_id: str
    password: str
    remember_password: bool = False


class ReconnectRequest(BaseModel):
    password: str | None = None
    remember_password: bool = False


class AccountResponse(BaseModel):
    apple_id: str
    status: AccountStatus
    status_message: str | None = None
    last_token_refresh_at: str | None = None
    password_saved: bool = False


class TwoFactorSubmit(BaseModel):
    code: str


class SmsSendRequest(BaseModel):
    device_index: int


class TwoStepSubmit(BaseModel):
    device_index: int
    code: str


class BackupConfigCreate(BaseModel):
    backup_drive: bool = False
    backup_photos: bool = False
    backup_contacts: bool = False
    backup_calendar: bool = False
    backup_notes: bool = False
    backup_reminders: bool = False
    drive_config_mode: DriveConfigMode = DriveConfigMode.SIMPLE
    drive_folders_simple: list[str] | None = None
    drive_folders_advanced: str | None = None
    photos_include_family: bool = False
    shared_library_id: str | None = None
    photos_personal_layout: Literal["legacy", "albums", "years", "months"] = "legacy"
    photos_shared_layout: Literal["legacy", "albums", "years", "months"] = "legacy"
    photos_collision_policy: Literal["error", "suffix"] = "error"
    photos_combine_libraries: bool = False
    photos_personal_album_ids: list[str] | None = None
    photos_personal_excluded_album_ids: list[str] = Field(default_factory=list)
    photos_shared_album_ids: list[str] | None = None
    photos_shared_excluded_album_ids: list[str] = Field(default_factory=list)
    photos_personal_unfiled: bool = True
    photos_shared_unfiled: bool = True
    contacts_sync_policy: SyncPolicy = SyncPolicy.ARCHIVE
    drive_sync_policy: SyncPolicy = SyncPolicy.DELETE
    photos_sync_policy: SyncPolicy = SyncPolicy.KEEP
    exclusions: list[str] | None = None
    destination: str = ""

    @model_validator(mode="after")
    def compatible_photo_roots(self):
        if self.photos_combine_libraries and self.photos_personal_layout != self.photos_shared_layout:
            raise ValueError(t("backup.combine_requires_same_layout"))
        return self


class BackupConfigResponse(BaseModel):
    apple_id: str
    backup_drive: bool
    backup_photos: bool
    backup_contacts: bool = False
    backup_calendar: bool = False
    backup_notes: bool = False
    backup_reminders: bool = False
    drive_config_mode: DriveConfigMode
    drive_folders_simple: list[str] | None = None
    drive_folders_advanced: str | None = None
    photos_include_family: bool
    shared_library_id: str | None = None
    photos_personal_layout: Literal["legacy", "albums", "years", "months"] = "legacy"
    photos_shared_layout: Literal["legacy", "albums", "years", "months"] = "legacy"
    photos_collision_policy: Literal["error", "suffix"] = "error"
    photos_combine_libraries: bool = False
    photos_personal_album_ids: list[str] | None = None
    photos_personal_excluded_album_ids: list[str] = Field(default_factory=list)
    photos_shared_album_ids: list[str] | None = None
    photos_shared_excluded_album_ids: list[str] = Field(default_factory=list)
    photos_personal_unfiled: bool = True
    photos_shared_unfiled: bool = True
    contacts_sync_policy: SyncPolicy = SyncPolicy.ARCHIVE
    drive_sync_policy: SyncPolicy = SyncPolicy.DELETE
    photos_sync_policy: SyncPolicy = SyncPolicy.KEEP
    exclusions: list[str] | None = None
    destination: str
    last_backup_status: BackupStatus = BackupStatus.IDLE
    last_backup_at: str | None = None
    last_backup_message: str | None = None
    last_backup_stats: dict | None = None


class ScheduleUpdate(BaseModel):
    enabled: bool = False
    cron: str = "0 2 * * *"


class ScheduleResponse(BaseModel):
    enabled: bool
    cron: str


class BackupTriggerResponse(BaseModel):
    message: str
    apple_id: str


class DriveFolderInfo(BaseModel):
    name: str
    type: str  # "folder" or "file"
    size: int | None = None
