# API documentation

## Health check

`GET /api/health`

Checks whether the application can execute a basic database query.

### Successful response

```json
{
  "status": "ok"
}
```

Status: `200 OK`

### Unavailable response

```json
{
  "status": "unavailable"
}
```

Status: `503 Service Unavailable`

The endpoint intentionally returns no internal database or exception details.
