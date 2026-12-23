"""GitHub Releases update discovery for 隐读.

The reader only checks a public release feed. It never uploads books,
settings, or any other local data. Installing a downloaded release is a
deliberate user action so the running application is never overwritten.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from PySide6.QtCore import QThread, Signal


REPOSITORY = 'yuki2377ovo-gif/yin-reader'
RELEASE_API = f'https://api.github.com/repos/{REPOSITORY}/releases/latest'
RELEASE_ASSET = 'yin-reader-installer.exe'


class UpdateCheckError(RuntimeError):
    """A release feed could not be used safely."""


@dataclass(frozen=True)
class ReleaseInfo:
    version: str
    tag_name: str
    download_url: str
    release_url: str
    sha256: str = ''


@dataclass(frozen=True)
class UpdateResult:
    status: str
    release: ReleaseInfo | None = None

    @property
    def update_available(self):
        return self.status == 'update' and self.release is not None


def version_tuple(value):
    """Return a strict three-part release version, accepting an initial v."""
    text = str(value).strip()
    if text[:1].lower() == 'v':
        text = text[1:]
    text = text.split('-', 1)[0]
    parts = text.split('.')
    if len(parts) != 3 or any(not part.isdecimal() for part in parts):
        raise ValueError(f'Invalid release version: {value!r}')
    return tuple(int(part) for part in parts)


def is_newer(remote, current):
    return version_tuple(remote) > version_tuple(current)


def _sha256_from_digest(value):
    prefix = 'sha256:'
    return value[len(prefix):] if isinstance(value, str) and value.startswith(prefix) else ''


def latest_release(current_version, opener=None, timeout=8):
    """Get the newest compatible GitHub release without downloading it."""
    request = Request(RELEASE_API, headers={
        'Accept': 'application/vnd.github+json',
        'User-Agent': 'YinReader-Updater',
    })
    opener = opener or urlopen
    try:
        with opener(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode('utf-8'))
    except HTTPError as error:
        if error.code == 404:
            return UpdateResult('no_release')
        raise UpdateCheckError(f'GitHub 返回了错误（{error.code}）。') from error
    except (URLError, TimeoutError, OSError) as error:
        raise UpdateCheckError('无法连接 GitHub，请检查网络后重试。') from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise UpdateCheckError('收到的更新信息无法识别。') from error

    try:
        tag_name = payload['tag_name']
        version_tuple(tag_name)
        asset = next(item for item in payload.get('assets', []) if item.get('name') == RELEASE_ASSET)
        release = ReleaseInfo(
            version=str(tag_name).lstrip('vV'),
            tag_name=str(tag_name),
            download_url=asset['browser_download_url'],
            release_url=payload.get('html_url', asset['browser_download_url']),
            sha256=_sha256_from_digest(asset.get('digest', '')),
        )
    except (KeyError, StopIteration, TypeError, ValueError) as error:
        raise UpdateCheckError('最新发布包不完整，请稍后再试。') from error

    return UpdateResult('update' if is_newer(release.version, current_version) else 'latest', release)


class UpdateCheckThread(QThread):
    """Keep the update request off the reading window's UI thread."""
    result_ready = Signal(object)
    check_failed = Signal(str)

    def __init__(self, current_version, parent=None):
        super().__init__(parent)
        self.current_version = current_version

    def run(self):
        try:
            self.result_ready.emit(latest_release(self.current_version))
        except UpdateCheckError as error:
            self.check_failed.emit(str(error))
