import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components/riffwaechter"))
from dashboard import sync_resource, TARGET, URL


class Dashboard(unittest.IsolatedAsyncioTestCase):
    async def test_registration(self):
        items = [{"url": "/local/other.js"}]
        resources = Mock(async_get_info=AsyncMock(), async_items=lambda: items,
                         async_create_item=AsyncMock(), async_update_item=AsyncMock())
        await sync_resource(resources)
        resources.async_create_item.assert_awaited_once_with({"url": TARGET, "res_type": "module"})
        items.append({"id": "abc", "url": URL+"?v=15", "type":"module"})
        await sync_resource(resources)
        resources.async_update_item.assert_awaited_once_with("abc", {"url": TARGET, "res_type":"module"})
        items[-1]["url"] = TARGET
        await sync_resource(resources)
        resources.async_create_item.assert_awaited_once()
        resources.async_update_item.assert_awaited_once()
