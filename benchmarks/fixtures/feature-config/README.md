# Environment configuration

Add `AppConfig.from_env(base=None, env=None)`.

- Fields: `host: str = "127.0.0.1"`, `port: int = 8000`, `debug: bool = False`.
- Begin with defaults, then values from optional `base` mapping, then `APP_HOST`, `APP_PORT`, `APP_DEBUG` from `env`; later sources win.
- If `env` is omitted, read `os.environ`.
- Accept debug values `1,true,yes,on` and `0,false,no,off`, case-insensitively.
- Port must be an integer from 1 through 65535. Invalid port or debug values raise `ValueError`.
- Do not mutate input mappings.
