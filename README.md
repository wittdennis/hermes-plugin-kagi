# hermes-plugin-kagi

[Kagi](https://kagi.com) as the backend of the built-in `web_search` and `web_extract` tools of [Hermes Agent](https://github.com/NousResearch/hermes-agent).

Independent project, not affiliated with Kagi.

## Install

Create an API key at <https://kagi.com/api/keys>, then:

```sh
hermes plugins install https://github.com/wittdennis/hermes-plugin-kagi
hermes plugins enable kagi
hermes config set web.backend kagi
```

To use Kagi for only one of the tools, set `web.search_backend` or `web.extract_backend` instead of `web.backend`.

## Configuration

| Name | Where | Description |
| --- | --- | --- |
| `KAGI_API_KEY` | environment or `.env` | API key, required |
| `base_url` | `plugins.entries.kagi.settings` | API endpoint, for example a gateway. Default: `https://kagi.com/api/v1` |

## Data and cost

- Search queries and the URLs passed to `web_extract` go to `base_url`, together with the API key. Kagi [bills each request](https://kagi.com/api/pricing).
- Hermes retries failed requests through free providers. Set `web.keyless_rescue` to `false` to turn that off.

## Development

The tests need the Python environment of Hermes. This runs them in the image that CI uses:

```sh
image="$(sed -n 's/^ *image: //p' .github/workflows/test.yaml)"
podman run --rm -v "$PWD:/plugin:ro,z" -e PYTHONDONTWRITEBYTECODE=1 \
  --entrypoint /opt/hermes/.venv/bin/python \
  "$image" -m unittest discover -s /plugin/tests
```
