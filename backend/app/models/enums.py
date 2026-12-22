import enum


class UserRole(str, enum.Enum):
    admin = "admin"
    guide = "guide"
    student = "student"


class UserStatus(str, enum.Enum):
    invited = "invited"
    active = "active"
    suspended = "suspended"


class JoinMethod(str, enum.Enum):
    code = "code"
    guide_added = "guide_added"


class ReviewStatus(str, enum.Enum):
    pending = "pending"
    on_track = "on_track"
    needs_revision = "needs_revision"
    blocked = "blocked"
    approved = "approved"


class ProgressStatus(str, enum.Enum):
    on_track = "on_track"
    in_progress = "in_progress"
    blocked = "blocked"
    completed = "completed"
