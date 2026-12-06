import pytest
from fastapi import HTTPException

from app.main import _validate_image_url


@pytest.mark.parametrize(
    "url",
    [
        "https://res.cloudinary.com/demo/image/upload/v1/sample.jpg",
        "https://RES.CLOUDINARY.COM/demo/image/upload/sample.png",
        "https://res.cloudinary.com:443/demo/image/upload/sample.webp",
    ],
)
def test_allows_https_cloudinary_urls(url):
    assert _validate_image_url(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "http://res.cloudinary.com/demo/image/upload/sample.jpg",  # không phải https
        "https://169.254.169.254/latest/meta-data/",  # metadata cloud
        "https://localhost/admin",
        "https://res.cloudinary.com.evil.com/x.jpg",  # host giả mạo
        "https://user:pass@res.cloudinary.com/x.jpg",  # có userinfo
        "https://res.cloudinary.com:8443/x.jpg",  # cổng lạ
        "file:///etc/passwd",
        "not a url",
    ],
)
def test_rejects_untrusted_urls(url):
    with pytest.raises(HTTPException) as exc:
        _validate_image_url(url)
    assert exc.value.status_code == 400
