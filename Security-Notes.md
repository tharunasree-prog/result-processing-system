# Security notes

- Keep `SECRET_KEY`, database files, generated credentials, access tokens, and backups outside version control.
- Replace local demonstration accounts before deployment.
- Do not upload real student records or result data to a public repository.
- Use HTTPS and secure cookies in production.
- The app uses CSRF protection, rate limiting, role checks, and conservative response headers; conduct a full security review before a production rollout.
