"""
Framework-independent exceptions classes.
Define exception handlers app/api/exception_handlers.py
"""

from uuid import UUID


class ServiceError(Exception):
    pass

class AlreadyQueuedError(ServiceError):
    def __init__(self, user_id: UUID):
        self.user_id = user_id
        super().__init__(f"User {user_id} is already queued")

class AlreadyMatchedError(ServiceError):
    def __init__(self, user_id: UUID, match_id: UUID):
        self.user_id = user_id
        self.match_id = match_id
        super().__init__(f"User {user_id} is already matched in {match_id}")

class ArenaNotFoundError(ServiceError):
    def __init__(self, detail: str = "No active arena has that model ID."):
        self.detail = detail
        super().__init__(detail)

class UserNotFoundError(ServiceError):
    def __init__(self, detail: str = "No player has that tag."):
        self.detail = detail
        super().__init__(detail)


class FriendSelfError(ServiceError):
    def __init__(self):
        super().__init__("You can't add yourself as a friend.")


class BlockSelfError(ServiceError):
    def __init__(self):
        super().__init__("You can't block yourself.")


class RateLimitedError(ServiceError):
    def __init__(self, retry_after: int):
        self.retry_after = retry_after
        super().__init__(f"Rate limited; retry after {retry_after}s")


class TagError(ServiceError):
    """A user tag was rejected; `code`/`status_code`/`detail` map to PROTOCOL.md."""
    code: str
    status_code: int
    detail: str

    def __init__(self):
        super().__init__(self.detail)

class AvatarInvalidError(TagError):
    """Upload rejected; handled like tag errors."""
    code = "AVATAR_INVALID"
    status_code = 422
    detail = "Use a PNG, JPEG, or WebP image up to 2 MB."


class AvatarUploadTimeoutError(TagError):
    code = "AVATAR_UPLOAD_TIMEOUT"
    status_code = 408
    detail = "The profile picture upload took too long. Try again."


class ConversationTooLongError(TagError):
    code = "CONVERSATION_TOO_LONG"
    status_code = 422
    detail = "This conversation is too long. Start a new one."


class ConversationInvalidError(TagError):
    code = "CONVERSATION_INVALID"
    status_code = 422
    detail = "Messages must alternate, starting and ending with yours."


class ModelUnavailableError(TagError):
    code = "MODEL_UNAVAILABLE"
    status_code = 502
    detail = "The model didn't respond. Try again or pick another model."


class ChallengeAlreadyCompletedError(TagError):
    code = "CHALLENGE_ALREADY_COMPLETED"
    status_code = 409
    detail = "You've already completed today's challenge. A new one starts at midnight UTC."


class UsernameError(TagError):
    """A username (the changeable display name) was rejected; handled like tag errors."""


class UsernameInvalidError(UsernameError):
    code = "USERNAME_INVALID"
    status_code = 422
    detail = "Usernames are 1–32 characters and can't be blank."

class UsernameNotAllowedError(UsernameError):
    code = "USERNAME_NOT_ALLOWED"
    status_code = 422
    detail = "That username isn't allowed. Try something else."

class TagInvalidError(TagError):
    code = "TAG_INVALID"
    status_code = 422
    detail = "Tags are 3–24 characters: letters, numbers, and underscores."

class TagNotAllowedError(TagError):
    code = "TAG_NOT_ALLOWED"
    status_code = 422
    detail = "That tag isn't allowed. Try something else."

class TagTakenError(TagError):
    code = "TAG_TAKEN"
    status_code = 409
    detail = "That tag is already taken."

class TagAlreadySetError(TagError):
    code = "TAG_ALREADY_SET"
    status_code = 409
    detail = "Your tag is already set and can't be changed."

class TagRequiredError(TagError):
    code = "TAG_REQUIRED"
    status_code = 403
    detail = "Create your tag before joining a debate."


class AdminRequiredError(TagError):
    code = "FORBIDDEN"
    status_code = 403
    detail = "Only admins can do that."


class TopicsInvalidError(TagError):
    """An uploaded topic list failed validation; `detail` names the first bad line."""
    code = "TOPICS_INVALID"
    status_code = 422

    def __init__(self, detail: str):
        self.detail = detail
        super().__init__()


class PairingCodeInvalidError(TagError):
    code = "PAIRING_CODE_INVALID"
    status_code = 400
    detail = "That pairing code is wrong, used, or expired. Get a new one from the BILC page."


class TokenInvalidError(TagError):
    code = "TOKEN_INVALID"
    status_code = 401
    detail = "This device isn't paired anymore. Run `bilc pair` with a new code."


class TokenReusedError(TokenInvalidError):
    """An already-rotated refresh token came back, so it may have leaked; the device is now revoked."""

    def __init__(self, device_id: UUID):
        self.device_id = device_id
        super().__init__()


class BilcDeviceNotFoundError(TagError):
    code = "NOT_FOUND"
    status_code = 404
    detail = "You have no device with that ID."


class MatchNotFoundError(TagError):
    code = "NOT_FOUND"
    status_code = 404
    detail = "No match to show."


class FriendRequestNotFoundError(TagError):
    code = "NOT_FOUND"
    status_code = 404
    detail = "That friend request is no longer open."


class BilcModelNotFoundError(TagError):
    code = "NOT_FOUND"
    status_code = 404
    detail = "You have no device model with that ID."


class BilcModelOfflineError(TagError):
    code = "BILC_OFFLINE"
    status_code = 409
    detail = "That device isn't offering this model right now. Add it with `bilc model add`, restart `bilc run`, then try again."


class BilcOfflineError(TagError):
    code = "BILC_OFFLINE"
    status_code = 409
    detail = "That device isn't connected. Start it with `bilc run`, then try again."


class BilcBusyError(TagError):
    code = "BILC_BUSY"
    status_code = 409
    detail = "That device is already playing a debate."


class QueueInvalidError(TagError):
    code = "VALIDATION_ERROR"
    status_code = 422

    def __init__(self, detail: str):
        self.detail = detail
        super().__init__()


class InvalidCredentialsError(ServiceError):
    """Wrong password, unknown tag, or an account without a password: one answer for all three,
    so sign-in can't be used to discover which tags exist."""

    def __init__(self):
        super().__init__("Incorrect tag or password.")



class EndpointError(TagError):
    """A saved model endpoint (BYOK) was rejected; an instance may carry a more specific detail."""

    def __init__(self, detail: str | None = None):
        if detail is not None:
            self.detail = detail
        super().__init__()


class EndpointInvalidError(EndpointError):
    code = "ENDPOINT_INVALID"
    status_code = 422
    detail = "That endpoint isn't valid."


class EndpointKeyRequiredError(EndpointError):
    code = "ENDPOINT_KEY_REQUIRED"
    status_code = 422
    detail = "Enter the API key again to change the URL, so it is never sent somewhere new without you."


class EndpointLimitError(EndpointError):
    code = "ENDPOINT_LIMIT"
    status_code = 409
    detail = "You can save up to 10 endpoints. Remove one first."


class EndpointNotFoundError(EndpointError):
    code = "NOT_FOUND"
    status_code = 404
    detail = "You have no endpoint with that ID."


class ByokUnavailableError(EndpointError):
    code = "BYOK_UNAVAILABLE"
    status_code = 503
    detail = "Saving model endpoints is turned off on this server."


class CosmeticNotOwnedError(EndpointError):
    code = "COSMETIC_NOT_OWNED"
    status_code = 422
    detail = "You haven't unlocked that yet."


class AsyncNotAvailableError(TagError):
    code = "ASYNC_NOT_AVAILABLE"
    status_code = 409
    detail = "You can post a challenge after waiting two minutes in the Cloud or Quick Queue."


class AsyncAlreadyPendingError(TagError):
    code = "ASYNC_ALREADY_PENDING"
    status_code = 409
    detail = "You already have a challenge waiting for an opponent."


class AsyncInPlayError(TagError):
    code = "ASYNC_IN_PLAY"
    status_code = 409
    detail = "Someone is answering your challenge right now. Its result will arrive as a notification."


class LobbyError(TagError):
    """A custom lobby action was refused (PROTOCOL.md, "Custom lobbies"); an instance may carry a
    more specific detail."""

    def __init__(self, detail: str | None = None):
        if detail is not None:
            self.detail = detail
        super().__init__()


class LobbyNotFoundError(LobbyError):
    code = "NOT_FOUND"
    status_code = 404
    detail = "That lobby doesn't exist or you aren't in it."


class LobbyForbiddenError(LobbyError):
    code = "FORBIDDEN"
    status_code = 403
    detail = "Only the lobby's host can do that."


class InLobbyError(LobbyError):
    code = "IN_LOBBY"
    status_code = 409
    detail = "Leave your lobby first."


class LobbyFullError(LobbyError):
    code = "LOBBY_FULL"
    status_code = 409
    detail = "That lobby is full."


class LobbyNotReadyError(LobbyError):
    code = "LOBBY_NOT_READY"
    status_code = 409
    detail = "The lobby isn't ready to start."


class FriendOfflineError(LobbyError):
    code = "FRIEND_OFFLINE"
    status_code = 409
    detail = "You can only invite friends who are online."


class MessageInvalidError(LobbyError):
    code = "MESSAGE_INVALID"
    status_code = 422
    detail = "Messages are 1–300 characters of plain text."


class TopicInvalidError(LobbyError):
    code = "TOPIC_INVALID"
    status_code = 422
    detail = "That topic isn't allowed."
