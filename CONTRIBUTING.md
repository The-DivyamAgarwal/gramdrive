# Contributing

Thanks for your interest in GramDrive.

- Keep it dependency-free: Python 3.9+ standard library only.
- Secrets stay server-side: the bot token, password hashes and
  Telegram ids must never reach the browser or a share page.
- Run the tests before opening a pull request:

  ```sh
  python3 -m unittest discover -s tests -v
  ```

- New features need a test in `tests/test_app.py` and a README (or
  README) entry, including honest limits.
- Keep changes small and describe the user-visible behaviour in the PR.
