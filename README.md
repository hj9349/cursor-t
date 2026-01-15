# cursor-t

## Gmail에서 `Medium Daily Digest` 메일 링크만 추출하기

이 레포에는 Gmail로 수신된 `Medium Daily Digest` 메일들을 검색해서, 메일 본문(HTML/텍스트)에서 **링크(URL)만** 추출하는 스크립트가 포함되어 있습니다.

### 1) 준비물 (최초 1회)

- Google Cloud Console에서 **Gmail API 활성화**
- OAuth Client 생성: **Desktop app**
- 자격증명 JSON 다운로드 후, 프로젝트 루트에 `credentials.json`로 저장

### 2) 설치

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3) 실행 예시

- 기본(제목이 `Medium Daily Digest`인 메일 50개 스캔, 링크를 stdout으로 출력):

```bash
python3 extract_medium_daily_digest_links.py
```

- 결과를 파일로 저장:

```bash
python3 extract_medium_daily_digest_links.py --output links.txt
```

- Medium 링크만 남기기:

```bash
python3 extract_medium_daily_digest_links.py --only-medium --output links.txt
```

- `link.medium.com` 같은 추적 링크를 최종 URL로 해석:

```bash
python3 extract_medium_daily_digest_links.py --only-medium --resolve-redirects --output links.txt
```

### 4) Gmail 검색 쿼리 변경

기본 쿼리는 `subject:"Medium Daily Digest"` 입니다. 필요하면 Gmail 검색 문법으로 바꿀 수 있습니다:

```bash
python3 extract_medium_daily_digest_links.py --query 'from:medium.com subject:"Daily Digest"' --max-results 200
```
