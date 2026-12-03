"""Expose HiMedia poster wall as a Media Source（左侧边栏"媒体"入口)."""

import logging
from typing import Any

from homeassistant.components.media_player import BrowseError, MediaClass, MediaType
from homeassistant.components.media_source import (
    BrowseMediaSource,
    MediaSource,
    MediaSourceItem,
    PlayMedia,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from . import DOMAIN, HiMediaConfigEntry
from .media_player import POSTER_PREFIX, POSTER_ROOT, _is_video

_LOGGER = logging.getLogger(__name__)


async def async_get_media_source(hass: HomeAssistant) -> HiMediaSource:
    """Set up HiMedia media source."""
    entries = hass.config_entries.async_entries(DOMAIN)
    if not entries:
        raise ConfigEntryNotReady("未找到 HiMedia Player 配置")

    # 取第一个已配置 IP 的设备；MediaSource 是 domain 级的单例
    entry = next(
        (e for e in entries if e.runtime_data.host is not None), entries[0]
    )
    return HiMediaSource(hass, entry)


class HiMediaSource(MediaSource):
    """把海美迪海报墙暴露为媒体源."""

    name = "海美迪"

    def __init__(self, hass: HomeAssistant, entry: HiMediaConfigEntry) -> None:
        """Initialize."""
        super().__init__(DOMAIN)
        self.hass = hass
        self.entry = entry

    # ---------- MediaSource 接口 ----------

    async def async_browse_media(
        self,
        item: MediaSourceItem,
    ) -> BrowseMediaSource:
        """浏览海报墙."""
        device = self.entry.runtime_data
        if device.host is None:
            raise BrowseError("浏览海报墙需要配置设备 IP 地址")

        # 根节点：返回一个目录，里面是"海报墙"（复用 POSTER_ROOT 标识）
        if not item.identifier:
            return BrowseMediaSource(
                domain=DOMAIN,
                identifier=None,
                media_class=MediaClass.DIRECTORY,
                media_content_type=MediaType.VIDEO,
                title=self.name,
                can_play=False,
                can_expand=True,
                children_media_class=MediaClass.VIDEO,
                children=[
                    BrowseMediaSource(
                        domain=DOMAIN,
                        identifier=POSTER_ROOT,
                        media_class=MediaClass.DIRECTORY,
                        media_content_type=MediaType.VIDEO,
                        title="海报墙",
                        can_play=False,
                        can_expand=True,
                    )
                ],
            )

        # 展开海报墙
        if item.identifier == POSTER_ROOT:
            return await self._async_browse_posters(device)

        # 其他 identifier 一律视为可播放条目，直接返回单条目以便前端确认
        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=item.identifier,
            media_class=MediaClass.VIDEO,
            media_content_type=MediaType.VIDEO,
            title="海美迪",
            can_play=True,
            can_expand=False,
        )

    async def async_resolve_media(self, item: MediaSourceItem) -> PlayMedia:
        """返回 PlayMedia 让前端喂给 media_player.play_media.

        identifier 形如 ``poster|<url-or-path>``，和 media_player.play_media
        里 POSTER_PREFIX 分支的格式一致，前端会把 item.identifier 作为
        media_content_id 传过去，media_player 自己就能处理。
        """
        identifier = item.identifier
        if not identifier.startswith(POSTER_PREFIX):
            # MediaSource 播放必须带 POSTER_PREFIX 才能被 media_player 接住
            _LOGGER.warning(
                "MediaSource resolve_media 收到非海报条目，identifier=%s", identifier
            )
            raise BrowseError("只支持海报墙内的条目播放")

        return PlayMedia(url=identifier, mime_type="video/*")

    # ---------- 内部 ----------

    async def _async_browse_posters(self, device: Any) -> BrowseMediaSource:
        """读取 getPosterList 并转换成 MediaSource 条目."""
        posters = [
            item
            for item in await device.async_get_poster_list()
            if _is_video(item)
        ]
        children: list[BrowseMediaSource] = []
        seen: set[str] = set()
        for index, poster in enumerate(posters):
            key = str(poster.get("url") or poster.get("path") or f"item_{index}")
            media_id = f"{POSTER_PREFIX}{key}"
            # 避免 key 重复导致同名条目指向同一海报（同一目录下多部影片 path 相同）
            if media_id in seen:
                media_id = f"{media_id}#{index}"
            seen.add(media_id)
            title = str(
                poster.get("title")
                or poster.get("name")
                or key.rsplit("/", 1)[-1]
            ).strip()
            thumbnail = poster.get("extra1") or poster.get("extra2")
            if not isinstance(thumbnail, str) or not thumbnail.startswith("http"):
                thumbnail = None
            children.append(
                BrowseMediaSource(
                    domain=DOMAIN,
                    identifier=media_id,
                    media_class=MediaClass.VIDEO,
                    media_content_type=MediaType.VIDEO,
                    title=title,
                    can_play=True,
                    # 设 can_expand=True 让 HA 2026.11+ 的 media_player
                    # 代理层 content_filter 保留此条目（代理层只保留
                    # can_expand=True 的目录节点；虽然海报是叶子节点，
                    # 但额外的 can_expand=True 不会影响功能）
                    can_expand=True,
                    thumbnail=thumbnail,
                )
            )

        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=POSTER_ROOT,
            media_class=MediaClass.DIRECTORY,
            media_content_type=MediaType.VIDEO,
            title=f"海报墙（{len(children)}）",
            can_play=False,
            can_expand=True,
            children_media_class=MediaClass.VIDEO,
            children=children,
        )
