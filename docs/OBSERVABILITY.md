# Observability: Request ID, Sentry, OpenTelemetry

AutoSellerAI의 관측성 기본값은 **외부 전송 OFF**입니다. 로컬 개발에서는 Request ID만 항상 활성화되고, Sentry/OTLP 전송은 명시적으로 설정했을 때만 켜집니다.

## 기본 동작

- 모든 Seller API / Social API HTTP 응답에 `X-Request-ID`를 반환합니다.
- 클라이언트가 `X-Request-ID`를 보내면 해당 값을 상관관계 ID로 유지합니다.
- Sentry는 `SENTRY_DSN`이 있을 때만 활성화됩니다.
- OpenTelemetry는 `OTEL_ENABLED=true` **그리고** `OTEL_EXPORTER_OTLP_ENDPOINT`가 있을 때만 활성화됩니다.
- Sentry의 `send_default_pii`는 항상 false입니다.
- Authorization, Cookie, AutoSeller session, password/secret/token 계열 필드는 Sentry 전송 전에 필터링합니다.
- Worker task 실패와 Redis/RQ enqueue 실패도 Sentry에 task id/type/queue 태그와 함께 전송합니다.

## 환경변수

```dotenv
SENTRY_DSN=
SENTRY_TRACES_SAMPLE_RATE=0.05
SENTRY_PROFILES_SAMPLE_RATE=0.0

OTEL_ENABLED=false
OTEL_EXPORTER_OTLP_ENDPOINT=
OTEL_SERVICE_NAME=autoseller-api
```

OTLP HTTP endpoint 예:

```text
https://otel-collector.example.com/v1/traces
```

## 로컬 검증

```powershell
Invoke-WebRequest http://127.0.0.1:8001/health -Headers @{"X-Request-ID"="manual-test-001"} |
  Select-Object -ExpandProperty Headers
```

응답 헤더에 아래가 있어야 합니다.

```text
X-Request-ID: manual-test-001
```

관측성 상태:

```powershell
Invoke-RestMethod http://127.0.0.1:8001/api/v4/operations/observability |
  ConvertTo-Json -Depth 5
```

로컬 기본값은 대략 다음과 같습니다.

```json
{
  "sentry_enabled": false,
  "otel_enabled": false,
  "request_id_enabled": true,
  "send_default_pii": false
}
```

## Production 권장

1. Sentry DSN은 Secret Manager 또는 안전한 런타임 secret으로 주입합니다.
2. Sentry trace sampling은 초기 1~5%부터 시작합니다.
3. OTLP Collector는 TLS endpoint를 사용합니다.
4. 원문 주문/고객 PII를 span attribute나 Sentry tag에 추가하지 않습니다.
5. 배포 버전은 `APP_RELEASE`로 주입해 오류와 release를 연결합니다.
