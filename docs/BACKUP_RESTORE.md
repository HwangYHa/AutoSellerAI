# PostgreSQL Backup & Restore Drill

AutoSellerAI의 PostgreSQL은 Commerce OS의 source of truth입니다. 백업 파일에는 주문/고객/정산 등 민감한 데이터가 포함될 수 있으므로 Git에 커밋하지 않습니다.

## 백업 생성

PowerShell:

```powershell
cd G:\Dev\python-workspace\AutoSellerAI
python scripts\postgres_backup.py backup --output-dir backups
```

생성물:

- `backups/autoseller_<UTC>.dump`
- `backups/autoseller_<UTC>.dump.json`

Manifest에는 SHA-256, 파일 크기, 핵심 테이블 row count가 저장됩니다.

## 안전한 복구 드릴

```powershell
python scripts\postgres_backup.py drill --backup backups\autoseller_<UTC>.dump
```

드릴은 다음 순서로 동작합니다.

1. 백업 SHA-256 검증
2. 임시 PostgreSQL 데이터베이스 생성
3. `pg_restore` 실행
4. 핵심 테이블 row count 비교
5. Alembic revision 확인
6. 임시 데이터베이스 삭제

실제 `autoseller` 운영 DB는 변경하지 않습니다.

## 백업 + 복구 검증 한 번에

```powershell
python scripts\postgres_backup.py backup-and-drill --output-dir backups
```

정상 완료 기준:

```text
[backup] created: ...
[restore-drill] SUCCESS
```

## 주의

- `docker compose down -v`는 영속 PostgreSQL volume을 삭제할 수 있으므로 데이터 초기화 목적이 아니라면 사용하지 않습니다.
- 백업 파일은 암호화된 별도 저장소/NAS/클라우드에 보관하는 것을 권장합니다.
- 실제 운영 DB로의 destructive restore는 이 도구가 제공하지 않습니다. 운영 복구는 별도의 승인/런북 절차로 수행합니다.
