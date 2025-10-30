from unittest.mock import patch


def _mk_resp(status=200, json_obj=None, text_str=""):
    class R:
        def __init__(self):
            self.status_code = status
            self._json = json_obj
            self.text = text_str

        def json(self):
            if self._json is None:
                raise ValueError("no json")
            return self._json

    return R()


@patch("py_clob_client.http_helpers.helpers.requests.request")
@patch("py_clob_client.client.requests.Session")
def test_proxies_passed_and_no_session(session_cls, req):
    # lazy import to ensure patched paths are active
    from py_clob_client.client import ClobClient

    req.return_value = _mk_resp(status=200, json_obj={"ok": True})

    client = ClobClient(host="https://api.example.com", proxy="127.0.0.1:1080:user:pass")
    client.get_ok()

    # ensure Session is not constructed/used
    assert not session_cls.called

    # ensure proxies propagated per-call
    called_kwargs = req.call_args.kwargs
    assert "proxies" in called_kwargs
    proxies = called_kwargs["proxies"]
    assert isinstance(proxies, dict)
    assert proxies["http"].startswith("socks5h://user:pass@127.0.0.1:1080")
    assert proxies["https"].startswith("socks5h://user:pass@127.0.0.1:1080")


