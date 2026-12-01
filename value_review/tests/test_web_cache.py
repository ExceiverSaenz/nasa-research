"""The front end is served so that an update reaches the browser at once: the page is revalidated on every load and the
hashed files under assets/ are cached for good."""
import sys
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from value_review.service.app import create_app  # noqa: E402
from value_review.tests.test_service import Base  # noqa: E402


class WebCache(Base):
    def test_the_page_is_revalidated_and_the_assets_are_cached(self):
        web = Path(self.tmp.name) / 'web'
        (web / 'assets').mkdir(parents=True)
        (web / 'index.html').write_text('<!doctype html><title>x</title>', encoding='utf-8')
        (web / 'assets' / 'index-abc123.js').write_text('1', encoding='utf-8')
        with TestClient(create_app(self.config, web_dir=web), base_url='http://127.0.0.1') as client:
            page = client.get('/')
            self.assertEqual((page.status_code, page.headers['cache-control']), (200, 'no-cache'))
            again = client.get('/', headers={'If-None-Match': page.headers['etag']})
            self.assertEqual((again.status_code, again.headers['cache-control']), (304, 'no-cache'))   # revalidated, not downloaded
            asset = client.get('/assets/index-abc123.js')
            self.assertEqual((asset.status_code, asset.headers['cache-control']), (200, 'public, max-age=31536000, immutable'))
            self.assertEqual(client.get('/api/v1/health').status_code, 200)   # the API is not affected


if __name__ == '__main__':
    unittest.main()
