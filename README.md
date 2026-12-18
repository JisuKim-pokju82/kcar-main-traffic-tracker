# K Car 통합 메인 개편(12/23) 전후 트래픽 모니터링 대시보드

- **기준 기간 (개편 전 2주)**: `2026-12-09(수) ~ 2026-12-22(화)` (14일, 요일 균형 2사이클)
- **개편일**: `2026-12-23(수)`
- **데이터 소스**: Amplitude Daily Unique Users (UV) — 19개 랜딩페이지 + 11개 통합메인 클릭 이벤트
- **클라우드 자동 수집**: GitHub Actions (`daily_amplitude_tracker.yml`)가 PC 없이 매일 3회 (`00:35`, `08:35`, `14:35` KST) 증분 수집 및 자동 커밋·배포합니다.
- **대시보드**: `https://jisukim-pokju82.github.io/kcar-main-traffic-tracker/` (K Car e-biz실 데이터랩 포털 연동)
