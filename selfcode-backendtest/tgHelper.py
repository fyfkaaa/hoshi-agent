#!/usr/bin/env python3
"""Hoshi — CLI-агент с Telegram-инструментами на базе Telethon.

Запуск:
    python3 tgHelper.py

Конфигурация (.env рядом со скриптом или переменные окружения):
    TG_API_ID      — api_id c https://my.telegram.org/apps
    TG_API_HASH    — api_hash c https://my.telegram.org/apps
    TG_PHONE       — номер телефона (пусто -> спросит при первом входе)
    TG_PASSWORD    — пароль 2FA (необязательно)
    TG_SESSION     — имя файла сессии (по умолчанию hoshi_telethon)
    OPENAI_BASE_URL / OPENAI_API_KEY / OPENAI_MODEL

При первом запуске Telethon попросит номер телефона и код из Telegram и создаст
файл сессии (например hoshi_telethon.session) — держи его в .gitignore.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import importlib
import inspect
import json
import os
import pkgutil
import subprocess
from pathlib import Path
from typing import Any

from agents import (
    Agent,
    Runner,
    function_tool,
    set_default_openai_api,
    set_default_openai_client,
    set_tracing_disabled,
)
from agents.run import DEFAULT_MAX_TURNS
from agents.stream_events import RawResponsesStreamEvent
from openai import AsyncOpenAI
from openai.types.responses import ResponseTextDeltaEvent
from telethon import TelegramClient
from telethon.tl import functions as tlf
from telethon.tl import types as tlt

BASE_DIR = Path(__file__).resolve().parent


# --------------------------------------------------------------------------
# конфигурация
# --------------------------------------------------------------------------
def _load_dotenv(path: Path) -> None:
    """Читает .env в os.environ, не затирая уже заданные переменные."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in (chr(34), chr(39)):
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


_load_dotenv(BASE_DIR / ".env")


def _require(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(
            f"не задана переменная {name}. заполни .env рядом со скриптом "
            f"({BASE_DIR / '.env'}) или экспортируй её в окружении."
        )
    return value


# --------------------------------------------------------------------------
# клиент telegram
# --------------------------------------------------------------------------
_client: TelegramClient | None = None


def _tg() -> TelegramClient:
    if _client is None:
        raise RuntimeError("telethon-клиент не подключён: запусти tgHelper.py как точку входа")
    return _client


async def _connect() -> TelegramClient:
    api_id = int(_require("TG_API_ID"))
    api_hash = _require("TG_API_HASH")
    session_name = os.environ.get("TG_SESSION", "hoshi_telethon").strip() or "hoshi_telethon"
    phone = os.environ.get("TG_PHONE", "").strip()
    password = os.environ.get("TG_PASSWORD", "").strip()

    client = TelegramClient(str(BASE_DIR / session_name), api_id, api_hash)
    if phone:
        await client.start(phone=phone, password=password or None)
    else:
        await client.start(password=password or None)

    me = await client.get_me()
    print(
        f"telegram: вошёл как {me.first_name or ''} (@{me.username or '-'}), id={me.id}",
        flush=True,
    )
    return client


# --------------------------------------------------------------------------
# резолв сущностей и сериализация
# --------------------------------------------------------------------------
def _norm(value: Any) -> Any:
    """Убирает ведущий @ и превращает числовую строку в int."""
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("@"):
            text = text[1:]
        if text.lstrip("-").isdigit():
            return int(text)
        return text
    return value


async def _resolve(value: Any) -> Any:
    """Возвращает полную сущность (User / Chat / Channel)."""
    client = _tg()
    try:
        return await client.get_entity(_norm(value))
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"не удалось найти сущность {value!r}: {exc}") from exc


async def _input_peer(value: Any) -> tlt.InputPeer:
    client = _tg()
    try:
        return await client.get_input_entity(_norm(value))
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"не удалось получить peer для {value!r}: {exc}") from exc


async def _input_user(value: Any) -> tlt.InputUser:
    entity = await _resolve(value)
    if isinstance(entity, tlt.User):
        return tlt.InputUser(entity.id, entity.access_hash)
    raise RuntimeError(f"{value!r} — это не пользователь")


async def _input_channel(value: Any) -> tlt.InputChannel:
    entity = await _resolve(value)
    if isinstance(entity, tlt.Channel):
        return tlt.InputChannel(entity.id, entity.access_hash)
    raise RuntimeError(f"{value!r} — это не канал")


async def _chat_id(value: Any) -> int:
    entity = await _resolve(value)
    return entity.id


def _user_info(user: tlt.User) -> dict[str, Any]:
    return {
        "id": user.id,
        "username": user.username,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "phone": user.phone,
        "bot": user.bot,
        "verified": user.verified,
        "premium": getattr(user, "premium", None),
    }


def _chat_info(chat: Any) -> dict[str, Any]:
    if isinstance(chat, tlt.User):
        return _user_info(chat)
    if isinstance(chat, tlt.Channel):
        return {
            "id": chat.id,
            "type": "channel",
            "title": chat.title,
            "username": chat.username,
            "megagroup": chat.megagroup,
            "participants_count": chat.participants_count,
        }
    if isinstance(chat, tlt.Chat):
        return {
            "id": chat.id,
            "type": "group",
            "title": chat.title,
            "participants_count": chat.participants_count,
        }
    return {"id": getattr(chat, "id", None), "type": type(chat).__name__}


def _message_info(message: Any) -> dict[str, Any]:
    if message is None:
        return {}
    date = getattr(message, "date", None)
    media = getattr(message, "media", None)
    info: dict[str, Any] = {
        "id": getattr(message, "id", None),
        "date": date.isoformat() if isinstance(date, dt.datetime) else None,
        "text": (getattr(message, "message", "") or "")[:2000],
        "chat_id": getattr(message, "chat_id", None),
        "sender_id": getattr(message, "sender_id", None),
        "reply_to_msg_id": getattr(message, "reply_to_msg_id", None),
        "out": getattr(message, "out", None),
        "pinned": getattr(message, "pinned", None),
        "media": type(media).__name__ if media else None,
        "grouped_id": getattr(message, "grouped_id", None),
    }
    document = getattr(media, "document", None)
    if document is not None:
        info["file_name"] = getattr(document, "file_name", None)
        info["mime_type"] = getattr(document, "mime_type", None)
        info["size"] = getattr(document, "size", None)
    return info


def _jsonable(value: Any, _depth: int = 0) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (bytes, bytearray)):
        return f"<bytes len={len(value)}>"
    if isinstance(value, dt.datetime):
        return value.isoformat()
    if isinstance(value, dt.timedelta):
        return value.total_seconds()
    if _depth > 12:
        return str(value)
    if isinstance(value, dict):
        return {str(k): _jsonable(v, _depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v, _depth + 1) for v in value]
    if hasattr(value, "to_dict"):
        try:
            return _jsonable(value.to_dict(), _depth + 1)
        except Exception:  # noqa: BLE001
            pass
    if hasattr(value, "__dict__"):
        return {
            k: _jsonable(v, _depth + 1)
            for k, v in vars(value).items()
            if not k.startswith("_")
        }
    return str(value)


def _dump(value: Any, limit: int = 12000) -> str:
    text = json.dumps(_jsonable(value), ensure_ascii=False, indent=1, default=str)
    if len(text) > limit:
        text = text[:limit] + f"\n... [обрезано, всего {len(text)} символов]"
    return text


# --------------------------------------------------------------------------
# реестр инструментов
# --------------------------------------------------------------------------
TG_TOOLS: list[Any] = []


def tgtool(func):
    """Регистрирует функцию как инструмент агента и возвращает её как есть."""
    TG_TOOLS.append(function_tool(func))
    return func


@tgtool
def neofetch() -> str:
    """returns a fastfetch of system"""
    return subprocess.run(
        "neofetch", shell=True, check=False, capture_output=True, text=True
    ).stdout.strip()


# ==========================================================================
# АККАУНТ И ПРОФИЛЬ
# ==========================================================================


@tgtool
async def tg_get_me() -> str:
    """возвращает профиль текущего аккаунта: id, username, имя, телефон"""
    me = await _tg().get_me()
    return _dump(_user_info(me))


@tgtool
async def tg_get_entity(entity: str) -> str:
    """находит сущность telegram по username, @username, id или номеру телефона

    Args:
        entity: username (с @ или без), числовой id или номер телефона контакта.
    """
    return _dump(_chat_info(await _resolve(entity)))


@tgtool
async def tg_update_profile(
    first_name: str | None = None,
    last_name: str | None = None,
    about: str | None = None,
) -> str:
    """меняет имя, фамилию или bio (описание) профиля аккаунта

    Args:
        first_name: новое имя (None — не менять).
        last_name: новая фамилия (None — не менять).
        about: новое bio (None — не менять).
    """
    result = await _tg()(
        tlf.account.UpdateProfileRequest(first_name=first_name, last_name=last_name, about=about)
    )
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_update_username(username: str) -> str:
    """устанавливает новый username аккаунта

    Args:
        username: новый username без @.
    """
    result = await _tg()(tlf.account.UpdateUsernameRequest(username=username.lstrip("@")))
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_set_status(offline: bool = True) -> str:
    """переключает статус аккаунта: онлайн или оффлайн

    Args:
        offline: true — скрыться, false — быть онлайн.
    """
    result = await _tg()(tlf.account.UpdateStatusRequest(offline=offline))
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_get_profile_photos(entity: str, limit: int = 10) -> str:
    """возвращает список аватаров пользователя или чата

    Args:
        entity: пользователь или чат.
        limit: сколько аватаров вернуть.
    """
    photos = await _tg().get_profile_photos(entity, limit=limit)
    return _dump(
        [
            {
                "id": getattr(photo, "id", None),
                "dc_id": getattr(photo, "dc_id", None),
                "date": photo.date.isoformat() if getattr(photo, "date", None) else None,
            }
            for photo in photos
        ]
    )


@tgtool
async def tg_set_profile_photo(file_path: str) -> str:
    """загружает новый аватар профиля из локального файла

    Args:
        file_path: путь к изображению на диске.
    """
    client = _tg()
    uploaded = await client.upload_file(file_path)
    result = await client(tlf.photos.UploadProfilePhotoRequest(file=uploaded))
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_delete_profile_photos(photo_ids: list[int]) -> str:
    """удаляет аватары профиля по их id

    Args:
        photo_ids: список id аватаров (их даёт tg_get_profile_photos).
    """
    result = await _tg()(tlf.photos.DeletePhotosRequest(id=list(photo_ids)))
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_get_full_user(entity: str) -> str:
    """возвращает расширенные данные пользователя (bio, контакты, репосты)

    Args:
        entity: пользователь по username или id.
    """
    client = _tg()
    full = await client(tlf.users.GetFullUserRequest(id=await _input_user(entity)))
    return _dump(full)


# ==========================================================================
# ДИАЛОГИ И ЧАТЫ
# ==========================================================================


@tgtool
async def tg_get_dialogs(limit: int = 50, folder: int | None = None) -> str:
    """возвращает список чатов и диалогов аккаунта

    Args:
        limit: сколько диалогов вернуть.
        folder: папка (0 — все, 1 — архив, None — обычные).
    """
    client = _tg()
    dialogs = []
    async for dialog in client.iter_dialogs(limit=limit, folder=folder):
        dialogs.append(
            {
                "name": dialog.name,
                "id": getattr(dialog, "id", None),
                "type": "group" if getattr(dialog, "is_group", False) else
                        "channel" if getattr(dialog, "is_channel", False) else "user",
                "unread": getattr(dialog, "unread_count", None),
                "pinned": getattr(dialog, "pinned", None),
                "date": dialog.date.isoformat() if getattr(dialog, "date", None) else None,
            }
        )
    return _dump(dialogs)


@tgtool
async def tg_get_chat(entity: str) -> str:
    """возвращает краткую информацию о чате, канале или пользователе

    Args:
        entity: чат/канал/пользователь.
    """
    return _dump(_chat_info(await _resolve(entity)))


@tgtool
async def tg_get_full_chat(entity: str) -> str:
    """возвращает полную информацию о чате: описание, участники, настройки

    Args:
        entity: чат или канал.
    """
    client = _tg()
    resolved = await _resolve(entity)
    if isinstance(resolved, tlt.Channel):
        result = await client(tlf.channels.GetFullChannelRequest(channel=await _input_channel(entity)))
    else:
        result = await client(tlf.messages.GetFullChatRequest(chat_id=resolved.id))
    return _dump(result)


@tgtool
async def tg_create_group(title: str, members: list[str]) -> str:
    """создаёт группу и добавляет в неё участников

    Args:
        title: название группы.
        members: список username или id пользователей.
    """
    client = _tg()
    users = [await _input_user(member) for member in members]
    result = await client(tlf.messages.CreateChatRequest(users=users, title=title))
    chats = [chat for chat in getattr(result, "chats", [])]
    return _dump({"ok": True, "chats": [_chat_info(chat) for chat in chats]})


@tgtool
async def tg_create_channel(
    title: str, about: str = "", megagroup: bool = False
) -> str:
    """создаёт канал (broadcast) или мегагруппу (супергруппу)

    Args:
        title: название канала.
        about: описание канала.
        megagroup: true — создать группу, false — канал для рассылки.
    """
    client = _tg()
    result = await client(
        tlf.channels.CreateChannelRequest(
            title=title, about=about, megagroup=megagroup, broadcast=not megagroup
        )
    )
    chats = [_chat_info(chat) for chat in getattr(result, "chats", [])]
    return _dump({"ok": True, "chats": chats})


@tgtool
async def tg_edit_title(entity: str, title: str) -> str:
    """меняет название чата, группы или канала

    Args:
        entity: чат или канал.
        title: новое название.
    """
    client = _tg()
    resolved = await _resolve(entity)
    if isinstance(resolved, tlt.Channel):
        result = await client(
            tlf.channels.EditTitleRequest(channel=await _input_channel(entity), title=title)
        )
    else:
        result = await client(tlf.messages.EditChatTitleRequest(chat_id=resolved.id, title=title))
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_edit_about(entity: str, about: str) -> str:
    """меняет описание (bio) группы

    Args:
        entity: группа.
        about: новое описание.
    """
    result = await _tg()(tlf.messages.EditChatAboutRequest(peer=await _input_peer(entity), about=about))
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_delete_chat(entity: str) -> str:
    """полностью удаляет группу (для всех участников)

    Args:
        entity: группа.
    """
    result = await _tg()(tlf.messages.DeleteChatRequest(chat_id=await _chat_id(entity)))
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_delete_dialog(entity: str) -> str:
    """удаляет диалог из списка (историю у себя), не трогая собеседника

    Args:
        entity: чат или пользователь.
    """
    await _tg().delete_dialog(entity)
    return _dump({"ok": True, "deleted": entity})


@tgtool
async def tg_join_channel(entity: str) -> str:
    """подписывается на канал или вступает в группу

    Args:
        entity: канал или мегагруппа.
    """
    result = await _tg()(tlf.channels.JoinChannelRequest(channel=await _input_channel(entity)))
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_leave_channel(entity: str) -> str:
    """покидает канал или группу

    Args:
        entity: канал или мегагруппа.
    """
    result = await _tg()(tlf.channels.LeaveChannelRequest(channel=await _input_channel(entity)))
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_get_chat_photo(entity: str) -> str:
    """возвращает текущий аватар чата, канала или пользователя

    Args:
        entity: чат, канал или пользователь.
    """
    photos = await _tg().get_profile_photos(entity, limit=1)
    if not photos:
        return _dump({"photo": None})
    photo = photos[0]
    return _dump(
        {
            "id": getattr(photo, "id", None),
            "dc_id": getattr(photo, "dc_id", None),
            "date": photo.date.isoformat() if getattr(photo, "date", None) else None,
        }
    )


@tgtool
async def tg_set_dialog_pin(entity: str, pinned: bool = True) -> str:
    """закрепляет или открепляет диалог в списке чатов

    Args:
        entity: чат или пользователь.
        pinned: true — закрепить, false — открепить.
    """
    peer = tlt.InputDialogPeer(peer=await _input_peer(entity))
    result = await _tg()(tlf.messages.ToggleDialogPinRequest(peer=peer, pinned=pinned))
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_mark_dialog_unread(entity: str) -> str:
    """помечает диалог непрочитанным

    Args:
        entity: чат или пользователь.
    """
    peer = tlt.InputDialogPeer(peer=await _input_peer(entity))
    result = await _tg()(tlf.messages.MarkDialogUnreadRequest(peer=peer, unread=True))
    return _dump({"ok": True, "result": result})


# ==========================================================================
# УЧАСТНИКИ И ПРАВА
# ==========================================================================


@tgtool
async def tg_get_participants(entity: str, limit: int = 100, search: str = "") -> str:
    """возвращает список участников чата или канала

    Args:
        entity: чат или канал.
        limit: максимум участников.
        search: фильтр по имени или username.
    """
    participants = await _tg().get_participants(entity, limit=limit, search=search)
    return _dump(
        [
            {
                "id": getattr(participant, "user_id", None) or getattr(participant, "id", None),
                "user": _user_info(participant.user) if getattr(participant, "user", None) else None,
                "admin": getattr(participant, "admin_rights", None) is not None,
                "banned": getattr(participant, "banned_rights", None) is not None,
                "bot": getattr(getattr(participant, "user", None), "bot", None),
            }
            for participant in participants
        ]
    )


@tgtool
async def tg_get_permissions(entity: str, user: str | None = None) -> str:
    """возвращает права пользователя в чате (админ, бан, мут и т.д.)

    Args:
        entity: чат или канал.
        user: пользователь (None — права текущего аккаунта).
    """
    permissions = await _tg().get_permissions(entity, user)
    return _dump(permissions)


@tgtool
async def tg_add_participant(entity: str, user: str) -> str:
    """добавляет пользователя в группу или приглашает в канал

    Args:
        entity: группа или канал.
        user: пользователь по username или id.
    """
    client = _tg()
    resolved = await _resolve(entity)
    if isinstance(resolved, tlt.Channel):
        result = await client(
            tlf.channels.InviteToChannelRequest(
                channel=await _input_channel(entity), users=[await _input_user(user)]
            )
        )
    else:
        result = await client(
            tlf.messages.AddChatUserRequest(
                chat_id=resolved.id, user_id=await _input_user(user), fwd_limit=0
            )
        )
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_remove_participant(entity: str, user: str) -> str:
    """удаляет пользователя из группы (в канале — кик)

    Args:
        entity: группа или канал.
        user: пользователь по username или id.
    """
    client = _tg()
    resolved = await _resolve(entity)
    if isinstance(resolved, tlt.Channel):
        result = await client.kick_participant(entity, user)
    else:
        result = await client(
            tlf.messages.DeleteChatUserRequest(
                chat_id=resolved.id, user_id=await _input_user(user)
            )
        )
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_kick_user(entity: str, user: str) -> str:
    """кикает пользователя из группы или канала

    Args:
        entity: группа или канал.
        user: пользователь по username или id.
    """
    result = await _tg().kick_participant(entity, user)
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_ban_user(entity: str, user: str) -> str:
    """банит пользователя в канале или группе

    Args:
        entity: чат или канал.
        user: пользователь по username или id.
    """
    client = _tg()
    resolved = await _resolve(entity)
    if isinstance(resolved, tlt.Channel):
        rights = tlt.ChatBannedRights(until_date=None, view_messages=True)
        result = await client(
            tlf.channels.EditBannedRequest(
                channel=await _input_channel(entity),
                participant=await _input_peer(user),
                banned_rights=rights,
            )
        )
    else:
        result = await client.edit_permissions(entity, user, view_messages=False)
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_unban_user(entity: str, user: str) -> str:
    """снимает бан с пользователя

    Args:
        entity: чат или канал.
        user: пользователь по username или id.
    """
    client = _tg()
    resolved = await _resolve(entity)
    if isinstance(resolved, tlt.Channel):
        rights = tlt.ChatBannedRights(until_date=None, view_messages=False)
        result = await client(
            tlf.channels.EditBannedRequest(
                channel=await _input_channel(entity),
                participant=await _input_peer(user),
                banned_rights=rights,
            )
        )
    else:
        result = await client.edit_permissions(entity, user, view_messages=True)
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_restrict_user(
    entity: str,
    user: str,
    view_messages: bool = False,
    send_messages: bool = False,
    until_date: str | None = None,
) -> str:
    """ограничивает права пользователя в чате (мут, запрет ссылок и т.п.)

    Args:
        entity: чат или канал.
        user: пользователь по username или id.
        view_messages: false — запретить читать сообщения.
        send_messages: false — запретить писать.
        until_date: срок ограничения (ISO-дата) или None — навсегда.
    """
    result = await _tg().edit_permissions(
        entity,
        user,
        until_date=until_date,
        view_messages=view_messages,
        send_messages=send_messages,
    )
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_promote_user(
    entity: str,
    user: str,
    change_info: bool = True,
    delete_messages: bool = True,
    ban_users: bool = False,
    invite_users: bool = True,
    pin_messages: bool = True,
    title: str = "",
) -> str:
    """выдаёт пользователю права администратора

    Args:
        entity: чат или канал.
        user: пользователь по username или id.
        change_info: право менять информацию о чате.
        delete_messages: право удалять сообщения.
        ban_users: право банить участников.
        invite_users: право приглашать участников.
        pin_messages: право закреплять сообщения.
        title: ранг администратора (для каналов).
    """
    client = _tg()
    resolved = await _resolve(entity)
    if isinstance(resolved, tlt.Channel):
        rights = tlt.ChatAdminRights(
            change_info=change_info,
            post_messages=False,
            edit_messages=False,
            delete_messages=delete_messages,
            ban_users=ban_users,
            invite_users=invite_users,
            pin_messages=pin_messages,
            manage_call=False,
            anonymous=False,
        )
        result = await client(
            tlf.channels.EditAdminRequest(
                channel=await _input_channel(entity),
                user_id=await _input_user(user),
                admin_rights=rights,
                rank=title,
            )
        )
    else:
        result = await client(
            tlf.messages.EditChatAdminRequest(
                chat_id=resolved.id, user_id=await _input_user(user), is_admin=True
            )
        )
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_demote_user(entity: str, user: str) -> str:
    """снимает права администратора с пользователя

    Args:
        entity: чат или канал.
        user: пользователь по username или id.
    """
    client = _tg()
    resolved = await _resolve(entity)
    if isinstance(resolved, tlt.Channel):
        rights = tlt.ChatAdminRights(
            change_info=False,
            post_messages=False,
            edit_messages=False,
            delete_messages=False,
            ban_users=False,
            invite_users=False,
            pin_messages=False,
            manage_call=False,
            anonymous=False,
        )
        result = await client(
            tlf.channels.EditAdminRequest(
                channel=await _input_channel(entity),
                user_id=await _input_user(user),
                admin_rights=rights,
            )
        )
    else:
        result = await client(
            tlf.messages.EditChatAdminRequest(
                chat_id=resolved.id, user_id=await _input_user(user), is_admin=False
            )
        )
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_edit_admin(
    entity: str,
    user: str,
    change_info: bool | None = None,
    delete_messages: bool | None = None,
    ban_users: bool | None = None,
    invite_users: bool | None = None,
    pin_messages: bool | None = None,
    is_admin: bool | None = None,
) -> str:
    """точечно меняет набор прав администратора

    Args:
        entity: чат или канал.
        user: пользователь по username или id.
        change_info: право менять информацию о чате.
        delete_messages: право удалять сообщения.
        ban_users: право банить участников.
        invite_users: право приглашать участников.
        pin_messages: право закреплять сообщения.
        is_admin: true — сделать админом, false — снять.
    """
    result = await _tg().edit_admin(
        entity,
        user,
        change_info=change_info,
        delete_messages=delete_messages,
        ban_users=ban_users,
        invite_users=invite_users,
        pin_messages=pin_messages,
        is_admin=is_admin,
    )
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_get_admin_log(entity: str, limit: int = 50, search: str = "") -> str:
    """возвращает журнал действий администраторов чата

    Args:
        entity: чат или канал.
        limit: сколько записей вернуть.
        search: фильтр по тексту.
    """
    events = await _tg().get_admin_log(entity, limit=limit, search=search)
    return _dump(
        [
            {
                "id": getattr(event, "id", None),
                "date": event.date.isoformat() if getattr(event, "date", None) else None,
                "user_id": getattr(event, "user_id", None),
                "action": type(event.action).__name__ if getattr(event, "action", None) else None,
            }
            for event in events
        ]
    )


@tgtool
async def tg_get_stats(entity: str, message_id: int | None = None) -> str:
    """возвращает статистику сообщения или чата (просмотры, реакции)

    Args:
        entity: чат или канал.
        message_id: id сообщения (None — статистика чата).
    """
    result = await _tg().get_stats(entity, message_id)
    return _dump(result)


# ==========================================================================
# СООБЩЕНИЯ
# ==========================================================================


@tgtool
async def tg_send_message(
    entity: str,
    text: str,
    reply_to: int | None = None,
    parse_mode: str | None = None,
    link_preview: bool = True,
) -> str:
    """отправляет текстовое сообщение в чат, канал или пользователю

    Args:
        entity: чат, канал или пользователь.
        text: текст сообщения.
        reply_to: id сообщения, на которое отвечать.
        parse_mode: html, markdown или None (обычный текст).
        link_preview: показывать превью ссылок.
    """
    client = _tg()
    extra: dict[str, Any] = {}
    if parse_mode is not None:
        extra["parse_mode"] = parse_mode
    message = await client.send_message(
        entity, text, reply_to=reply_to, link_preview=link_preview, **extra
    )
    return _dump(_message_info(message))


@tgtool
async def tg_reply(entity: str, message_id: int, text: str) -> str:
    """отвечает на конкретное сообщение

    Args:
        entity: чат или канал.
        message_id: id сообщения, на которое отвечать.
        text: текст ответа.
    """
    client = _tg()
    message = await client.send_message(entity, text, reply_to=message_id)
    return _dump(_message_info(message))


@tgtool
async def tg_edit_message(entity: str, message_id: int, text: str) -> str:
    """редактирует своё сообщение

    Args:
        entity: чат или канал.
        message_id: id сообщения.
        text: новый текст.
    """
    message = await _tg().edit_message(entity, message_id, text)
    return _dump(_message_info(message))


@tgtool
async def tg_delete_messages(
    entity: str, message_ids: list[int], revoke: bool = True
) -> str:
    """удаляет сообщения (revoke — у всех участников)

    Args:
        entity: чат или канал.
        message_ids: список id сообщений.
        revoke: удалить у всех, а не только у себя.
    """
    result = await _tg().delete_messages(entity, list(message_ids), revoke=revoke)
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_forward_messages(
    from_entity: str, to_entity: str, message_ids: list[int]
) -> str:
    """пересылает сообщения из одного чата в другой

    Args:
        from_entity: откуда пересылать.
        to_entity: куда пересылать.
        message_ids: список id сообщений.
    """
    result = await _tg().forward_messages(to_entity, list(message_ids), from_peer=from_entity)
    return _dump([_message_info(message) for message in result])


@tgtool
async def tg_pin_message(entity: str, message_id: int) -> str:
    """закрепляет сообщение в чате

    Args:
        entity: чат или канал.
        message_id: id сообщения.
    """
    result = await _tg().pin_message(entity, message_id)
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_unpin_message(entity: str, message_id: int) -> str:
    """открепляет сообщение в чате

    Args:
        entity: чат или канал.
        message_id: id сообщения.
    """
    result = await _tg().unpin_message(entity, message_id)
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_read_history(entity: str, max_id: int = 0) -> str:
    """отмечает историю чата прочитанной до указанного сообщения

    Args:
        entity: чат или канал.
        max_id: id сообщения, до которого считать прочитанным (0 — всё).
    """
    result = await _tg()(tlf.messages.ReadHistoryRequest(peer=await _input_peer(entity), max_id=max_id))
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_mark_read(entity: str, message_id: int | None = None) -> str:
    """подтверждает прочтение сообщений чата

    Args:
        entity: чат или канал.
        message_id: id сообщения (None — подтвердить всё).
    """
    result = await _tg().send_read_acknowledge(entity, message_id)
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_get_history(
    entity: str,
    limit: int = 20,
    search: str | None = None,
    offset_id: int = 0,
    min_id: int = 0,
    max_id: int = 0,
) -> str:
    """возвращает последние сообщения чата или канала

    Args:
        entity: чат или канал.
        limit: сколько сообщений вернуть.
        search: строка поиска по тексту сообщений.
        offset_id: брать сообщения старше этого id.
        min_id: брать сообщения новее этого id.
        max_id: брать сообщения старше этого id.
    """
    client = _tg()
    messages = []
    async for message in client.iter_messages(
        entity,
        limit=limit,
        search=search or None,
        offset_id=offset_id,
        min_id=min_id,
        max_id=max_id,
    ):
        messages.append(_message_info(message))
    return _dump(messages)


@tgtool
async def tg_get_messages(entity: str, message_ids: list[int]) -> str:
    """возвращает конкретные сообщения по их id

    Args:
        entity: чат или канал.
        message_ids: список id сообщений.
    """
    messages = await _tg().get_messages(entity, ids=list(message_ids))
    if messages is None:
        items: list[Any] = []
    elif isinstance(messages, list):
        items = list(messages)
    else:
        items = [messages]
    return _dump([_message_info(message) for message in items if message is not None])


@tgtool
async def tg_search_in_chat(entity: str, query: str, limit: int = 30) -> str:
    """ищет сообщения по тексту внутри одного чата

    Args:
        entity: чат или канал.
        query: поисковый запрос.
        limit: сколько сообщений вернуть.
    """
    client = _tg()
    messages = []
    async for message in client.iter_messages(entity, limit=limit, search=query):
        messages.append(_message_info(message))
    return _dump(messages)


@tgtool
async def tg_global_search(query: str, limit: int = 30) -> str:
    """ищет сообщения по всем чатам аккаунта

    Args:
        query: поисковый запрос.
        limit: сколько сообщений вернуть.
    """
    result = await _tg()(
        tlf.messages.SearchRequest(
            peer=tlt.InputPeerEmpty(),
            q=query,
            filter=tlt.InputMessagesFilterEmpty(),
            min_date=None,
            max_date=None,
            offset_id=0,
            add_offset=0,
            limit=limit,
            max_id=0,
            min_id=0,
            hash=0,
        )
    )
    return _dump([_message_info(message) for message in getattr(result, "messages", [])])


@tgtool
async def tg_send_reaction(entity: str, message_id: int, emoji: str) -> str:
    """ставит реакцию (эмодзи) на сообщение

    Args:
        entity: чат или канал.
        message_id: id сообщения.
        emoji: символ реакции, например "👍".
    """
    result = await _tg()(
        tlf.messages.SendReactionRequest(
            peer=await _input_peer(entity),
            msg_id=message_id,
            reaction=[tlt.ReactionEmoji(emoticon=emoji)],
        )
    )
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_get_unread_mentions(entity: str, limit: int = 20) -> str:
    """возвращает непрочитанные упоминания (реплаи-теги) в чате

    Args:
        entity: чат или канал.
        limit: сколько упоминаний вернуть.
    """
    result = await _tg()(
        tlf.messages.GetUnreadMentionsRequest(
            peer=await _input_peer(entity),
            offset_id=0,
            add_offset=0,
            limit=limit,
            max_id=0,
            min_id=0,
        )
    )
    return _dump([_message_info(message) for message in getattr(result, "messages", [])])


# ==========================================================================
# ФАЙЛЫ И МЕДИА
# ==========================================================================


@tgtool
async def tg_send_file(
    entity: str,
    file_path: str,
    caption: str | None = None,
    force_document: bool = False,
    reply_to: int | None = None,
) -> str:
    """отправляет файл, фото или видео в чат

    Args:
        entity: чат, канал или пользователь.
        file_path: путь к файлу на диске или ссылка.
        caption: подпись к файлу.
        force_document: отправить именно как файл, а не как фото/видео.
        reply_to: id сообщения, на которое отвечать.
    """
    client = _tg()
    message = await client.send_file(
        entity,
        file_path,
        caption=caption,
        force_document=force_document,
        reply_to=reply_to,
    )
    return _dump(_message_info(message))


@tgtool
async def tg_upload_file(file_path: str) -> str:
    """загружает файл на сервер telegram без отправки (для последующего использования)

    Args:
        file_path: путь к файлу на диске.
    """
    uploaded = await _tg().upload_file(file_path)
    return _dump(uploaded)


@tgtool
async def tg_download_media(
    entity: str, message_id: int, output_path: str = ""
) -> str:
    """скачивает медиа из сообщения

    Args:
        entity: чат или канал.
        message_id: id сообщения с медиа.
        output_path: куда сохранить (пусто — в текущую папку).
    """
    client = _tg()
    message = await client.get_messages(entity, ids=message_id)
    path = await client.download_media(message, file=output_path or None)
    return _dump({"saved_to": path})


@tgtool
async def tg_download_profile_photo(entity: str, output_path: str = "") -> str:
    """скачивает аватар пользователя или чата

    Args:
        entity: пользователь, чат или канал.
        output_path: куда сохранить (пусто — в текущую папку).
    """
    path = await _tg().download_profile_photo(entity, file=output_path or None)
    return _dump({"saved_to": path})


@tgtool
async def tg_send_location(entity: str, latitude: float, longitude: float) -> str:
    """отправляет геопозицию в чат

    Args:
        entity: чат, канал или пользователь.
        latitude: широта.
        longitude: долгота.
    """
    client = _tg()
    message = await client.send_message(
        entity, file=tlt.InputGeoPoint(latitude, longitude)
    )
    return _dump(_message_info(message))


@tgtool
async def tg_get_web_preview(url: str) -> str:
    """получает превью (заголовок, описание) ссылки

    Args:
        url: адрес страницы.
    """
    result = await _tg()(tlf.messages.GetWebPagePreviewRequest(message=url))
    return _dump(result)


# ==========================================================================
# ИСТОРИЯ, ЧЕРНОВИКИ И ПРОЧЕЕ
# ==========================================================================


@tgtool
async def tg_delete_history(entity: str, max_id: int = 0) -> str:
    """удаляет историю сообщений чата у себя

    Args:
        entity: чат или канал.
        max_id: удалять до этого id (0 — всю историю).
    """
    result = await _tg()(
        tlf.messages.DeleteHistoryRequest(
            peer=await _input_peer(entity), max_id=max_id, revoke=True
        )
    )
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_save_draft(entity: str, text: str) -> str:
    """сохраняет черновик сообщения в чате

    Args:
        entity: чат или канал.
        text: текст черновика.
    """
    result = await _tg()(
        tlf.messages.SaveDraftRequest(
            peer=await _input_peer(entity), message=text, no_webpage=False
        )
    )
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_get_scheduled_messages(entity: str) -> str:
    """возвращает отложенные (запланированные) сообщения чата

    Args:
        entity: чат или канал.
    """
    result = await _tg()(
        tlf.messages.GetScheduledMessagesRequest(peer=await _input_peer(entity), id=[])
    )
    return _dump([_message_info(message) for message in getattr(result, "messages", [])])


@tgtool
async def tg_get_available_reactions(hash: int = 0) -> str:
    """возвращает список доступных реакций (эмодзи), которые можно ставить на сообщения

    Args:
        hash: курсор пагинации telegram (обычно 0).
    """
    result = await _tg()(tlf.messages.GetAvailableReactionsRequest(hash=hash))
    return _dump(result)


@tgtool
async def tg_toggle_no_forward(entity: str, enabled: bool = True) -> str:
    """запрещает или разрешает пересылку сообщений в чате

    Args:
        entity: чат или канал.
        enabled: true — запретить пересылку.
    """
    result = await _tg()(
        tlf.messages.ToggleNoForwardsRequest(
            peer=await _input_peer(entity), enabled=enabled
        )
    )
    return _dump({"ok": True, "result": result})


# ==========================================================================
# КОНТАКТЫ
# ==========================================================================


@tgtool
async def tg_get_contacts() -> str:
    """возвращает список контактов аккаунта"""
    result = await _tg()(tlf.contacts.GetContactsRequest(hash=0))
    return _dump(
        [
            {
                "id": getattr(contact, "user_id", None),
                "first_name": getattr(contact, "first_name", None),
                "last_name": getattr(contact, "last_name", None),
                "phone": getattr(contact, "phone", None),
                "mutual": getattr(contact, "mutual", None),
            }
            for contact in getattr(result, "contacts", [])
        ]
    )


@tgtool
async def tg_add_contact(
    entity: str, first_name: str = "", last_name: str = ""
) -> str:
    """добавляет пользователя в контакты

    Args:
        entity: пользователь по username или id.
        first_name: имя для контакта.
        last_name: фамилия для контакта.
    """
    client = _tg()
    resolved = await _resolve(entity)
    phone = getattr(resolved, "phone", "") or ""
    result = await client(
        tlf.contacts.AddContactRequest(
            id=await _input_user(entity),
            first_name=first_name or (getattr(resolved, "first_name", "") or ""),
            last_name=last_name or (getattr(resolved, "last_name", "") or ""),
            phone=phone,
        )
    )
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_delete_contact(entity: str) -> str:
    """удаляет пользователя из контактов

    Args:
        entity: пользователь по username или id.
    """
    result = await _tg()(tlf.contacts.DeleteContactsRequest(id=[await _input_user(entity)]))
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_block_user(entity: str) -> str:
    """блокирует пользователя

    Args:
        entity: пользователь по username или id.
    """
    result = await _tg()(tlf.contacts.BlockRequest(id=await _input_peer(entity)))
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_unblock_user(entity: str) -> str:
    """разблокирует пользователя

    Args:
        entity: пользователь по username или id.
    """
    result = await _tg()(tlf.contacts.UnblockRequest(id=await _input_peer(entity)))
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_get_blocked(limit: int = 100) -> str:
    """возвращает список заблокированных пользователей

    Args:
        limit: сколько записей вернуть.
    """
    result = await _tg()(tlf.contacts.GetBlockedRequest(offset=0, limit=limit))
    return _dump(
        [
            {"id": getattr(blocked, "user_id", None), "date": getattr(blocked, "date", None)}
            for blocked in getattr(result, "blocked", [])
        ]
    )


@tgtool
async def tg_resolve_username(username: str) -> str:
    """ищет пользователя или канал по username

    Args:
        username: username без @.
    """
    result = await _tg()(tlf.contacts.ResolveUsernameRequest(username=username.lstrip("@")))
    return _dump(result)


# ==========================================================================
# ИНВАЙТ-ССЫЛКИ
# ==========================================================================


def _invite_hash(link: str) -> str:
    text = link.strip()
    if "joinchat/" in text:
        return text.split("joinchat/", 1)[1].strip("/")
    if text.startswith("+"):
        return text[1:]
    return text.rstrip("/").split("/")[-1]


@tgtool
async def tg_create_invite_link(
    entity: str,
    title: str = "",
    expire_days: int | None = None,
    usage_limit: int | None = None,
) -> str:
    """создаёт пригласительную ссылку в чат или канал

    Args:
        entity: чат или канал.
        title: название ссылки.
        expire_days: через сколько дней ссылка перестанет работать.
        usage_limit: максимум переходов по ссылке.
    """
    expire_date = None
    if expire_days:
        expire_date = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=expire_days)
    result = await _tg()(
        tlf.messages.ExportChatInviteRequest(
            peer=await _input_peer(entity),
            title=title or None,
            expire_date=expire_date,
            usage_limit=usage_limit,
        )
    )
    return _dump(result)


@tgtool
async def tg_edit_invite_link(
    entity: str,
    link: str,
    title: str = "",
    revoke: bool = False,
) -> str:
    """редактирует или отзывает пригласительную ссылку

    Args:
        entity: чат или канал.
        link: сама ссылка.
        title: новое название ссылки.
        revoke: true — отозвать ссылку.
    """
    result = await _tg()(
        tlf.messages.EditExportedChatInviteRequest(
            peer=await _input_peer(entity),
            link=link,
            title=title or None,
            revoked=revoke,
        )
    )
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_join_chat(invite_link: str) -> str:
    """вступает в чат по пригласительной ссылке

    Args:
        invite_link: ссылка вида https://t.me/+abc или https://t.me/joinchat/abc.
    """
    result = await _tg()(tlf.messages.ImportChatInviteRequest(hash=_invite_hash(invite_link)))
    return _dump({"ok": True, "result": result})


@tgtool
async def tg_check_invite_link(invite_link: str) -> str:
    """проверяет пригласительную ссылку: кто автор, название, срок действия

    Args:
        invite_link: пригласительная ссылка.
    """
    result = await _tg()(tlf.messages.CheckChatInviteRequest(hash=_invite_hash(invite_link)))
    return _dump(result)


# ==========================================================================
# УНИВЕРСАЛЬНЫЙ ДОСТУП К API
# ==========================================================================

_TL_INDEX: dict[str, Any] | None = None


def _tl_index() -> dict[str, Any]:
    """Индекс всех raw-запросов telegram (telethon.tl.functions.*)."""
    global _TL_INDEX
    if _TL_INDEX is None:
        index: dict[str, Any] = {}
        package = importlib.import_module("telethon.tl.functions")
        for info in pkgutil.iter_modules(package.__path__):
            module = importlib.import_module(f"telethon.tl.functions.{info.name}")
            for name in dir(module):
                obj = getattr(module, name)
                if inspect.isclass(obj) and name.endswith("Request"):
                    index.setdefault(name, obj)
        _TL_INDEX = index
    return _TL_INDEX


@tgtool
async def tg_list_methods(query: str = "") -> str:
    """показывает все доступные методы telethon: клиентские и raw-запросы

    Args:
        query: подстрока для фильтра (пусто — всё).
    """
    needle = query.strip().lower()
    client_methods = sorted(
        name
        for name in dir(TelegramClient)
        if not name.startswith("_") and not inspect.isclass(getattr(TelegramClient, name, None))
    )
    tl_requests = sorted(_tl_index().keys())
    if needle:
        client_methods = [name for name in client_methods if needle in name.lower()]
        tl_requests = [name for name in tl_requests if needle in name.lower()]
    return _dump(
        {
            "client_methods": client_methods,
            "tl_requests": tl_requests,
            "hint": "вызови tg_call с именем метода и json-аргументами",
        }
    )




# ==========================================================================
# АГЕНТ
# ==========================================================================


class HoshiCLI:
    """CLI-агент Hoshi с доступом к telegram через telethon."""

    def __init__(self) -> None:
        self.client = AsyncOpenAI(
            base_url=os.environ.get("OPENAI_BASE_URL", "https://triklz27.ru/v1"),
            api_key=_require("OPENAI_API_KEY"),
        )
        set_default_openai_client(self.client)
        set_default_openai_api("chat_completions")
        set_tracing_disabled(True)

        self.hoshiAgent = Agent(
            name="Hoshi",
            instructions=(
                "answer on russian, shortly and lowercase. "
                "ты управляешь telegram через инструменты tg_*: читай и отправляй "
                "сообщения, работай с чатами, каналами, участниками, контактами и файлами. "
                "если в задаче не хватает явного инструмента — используй tg_call с именем "
                "raw-запроса telegram (список имён даёт tg_list_methods). "
                "перед разрушительными действиями (удаление, бан, выход из чата) уточняй "
                "детали, если они неочевидны. ответ пользователю — коротко, по-русски, "
                "строчными буквами."
            ),
            model=os.environ.get("OPENAI_MODEL", "minimax-m4"),
            tools=list(TG_TOOLS),
        )


# ==========================================================================
# CLI
# ==========================================================================


async def _repl(agent: Agent) -> None:
    items: list[Any] = []
    print("hoshi на связи. введите запрос, 'exit' — выход.", flush=True)
    while True:
        try:
            line = await asyncio.to_thread(input, " > ")
        except (EOFError, KeyboardInterrupt):
            print()
            break
        text = line.strip()
        if not text:
            continue
        if text.lower() in {"exit", "quit", "q"}:
            break

        items.append({"role": "user", "content": text})
        try:
            result = Runner.run_streamed(agent, items, max_turns=DEFAULT_MAX_TURNS)
            async for event in result.stream_events():
                if isinstance(event, RawResponsesStreamEvent) and isinstance(
                    event.data, ResponseTextDeltaEvent
                ):
                    print(event.data.delta, end="", flush=True)
            print(flush=True)
            items = result.to_input_list()
        except Exception as exc:  # noqa: BLE001
            print(f"\n[ошибка запроса] {exc}", flush=True)


async def _main() -> None:
    global _client
    _client = await _connect()
    try:
        await _repl(HoshiCLI().hoshiAgent)
    finally:
        await _client.disconnect()


if __name__ == "__main__":
    asyncio.run(_main())


@tgtool
async def tg_call(method: str, args: str = "{}") -> str:
    """универсальный вызов любого метода telethon или raw-запроса telegram

    Args:
        method: имя метода клиента (например "get_participants") либо имя raw-запроса (например "GetHistoryRequest").
        args: json-объект с аргументами метода. Поля entity, peer, user, chat, to, from_entity принимают username или id.
    """
    client = _tg()
    try:
        kwargs = json.loads(args) if args and args.strip() else {}
    except json.JSONDecodeError as exc:
        return f"невалидный json в args: {exc}"
    if not isinstance(kwargs, dict):
        return "args должен быть json-объектом"

    entity_keys = ("entity", "peer", "user", "chat", "to", "from_entity", "target", "admin")
    for key in list(kwargs):
        if key in entity_keys and isinstance(kwargs[key], (str, int)):
            try:
                kwargs[key] = await _input_peer(kwargs[key])
            except Exception as exc:  # noqa: BLE001
                return f"не удалось разрешить {key}={kwargs[key]!r}: {exc}"

    attribute = getattr(client, method, None)
    if callable(attribute):
        try:
            result = attribute(**kwargs)
            if inspect.isawaitable(result):
                result = await result
            if hasattr(result, "__aiter__"):
                collected = []
                async for item in result:
                    collected.append(_message_info(item))
                    if len(collected) >= 100:
                        break
                return _dump(collected)
            return _dump(result)
        except Exception as exc:  # noqa: BLE001
            return f"ошибка вызова {method}: {exc}"

    request_cls = _tl_index().get(method)
    if request_cls is None:
        return (
            f"неизвестный метод {method!r}. "
            "вызови tg_list_methods, чтобы увидеть доступные имена."
        )
    try:
        result = await client(request_cls(**kwargs))
        return _dump(result)
    except Exception as exc:  # noqa: BLE001
        return f"ошибка вызова {method}: {exc}"
