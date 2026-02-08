# Role
너는 Python 백엔드 엔지니어이자 데이터 마이그레이션 전문가야.

# Objective
현재 연결된 Notion MCP를 통해 나의 Notion 워크스페이스에서 특정 날짜 이후의 게시글 데이터를 가져와서, 나의 Supabase 데이터베이스로 마이그레이션하는 Python 스크립트를 작성해줘. 이때, **데이터의 로컬 스냅샷 저장(Local First)**, **병렬 이미지 다운로드**, **HTML 변환 계층**, 그리고 **보안 정보 마스킹(Redaction)** 기능이 포함되어야 함.

# Context & Constraints
1. **Source (Notion)**: 
   - Notion MCP가 이미 연결되어 있음.
   - 대상: 2025년 10월 1일 이후에 작성된 페이지들만 필터링.
   - 가져올 데이터: 제목, 작성일, 본문 내용(Blocks), 커버 이미지, 본문 내 포함된 이미지.

2. **Destination (Supabase)**:
   - **Environment Variables**:
     os.environ["SUPABASE_URL"] = "https://wrkainkcjswuuotxztrx.supabase.co"
     os.environ["SUPABASE_KEY"] = "YOUR_SERVICE_ROLE_KEY" (사용자: 이 부분은 실제 키로 대체해서 입력 예정)
     관련 key는 .env.local 파일에 저장되어 있음.
   - **Storage**: 'images' 라는 버킷에 이미지를 업로드해야 함.

3. **Critical Requirement (Advanced Features)**:
   - **Image Handling**: Notion API의 단기 URL 문제를 해결하기 위해 반드시 이미지를 다운로드 -> Supabase Storage 업로드 -> 영구 Public URL로 교체 과정 필요.
   - **Parallel Downloading**: `ThreadPoolExecutor` 등을 사용하여 본문 내 이미지를 병렬로 효율적으로 다운로드해야 함.
   - **Local First**: 모든 데이터는 먼저 `data/[slug]/` 디렉토리에 로컬 스냅샷(`content.json`, images)으로 저장되어야 함.
   - **HTML Conversion**: 프론트엔드 소비를 위해 Notion Block들을 시맨틱 HTML 태그(p, h1-h3, code, table, lists 등)로 변환하여 저장함.
   - **Security Redaction**: 본문이나 제목에 포함된 API Key(OpenAI, Notion, Supabase 등)는 자동으로 탐지하여 `[REDACTED]` 처리해야 함.
   - **Incremental Sync**: `--skip-existing` 플래그를 통해 이미 처리된 페이지는 건너뛸 수 있어야 함.

# Database Schema (PostgreSQL)
내 Supabase DB 스키마는 다음과 같아. 이 구조에 맞춰서 데이터를 넣어야 해.

```sql
-- Assets Table (이미지 메타데이터 저장소)
create table assets (
  id uuid default uuid_generate_v4() primary key,
  bucket text not null,
  path text not null,
  mime_type text,
  size bigint,
  kind text not null check (kind in ('image', 'pdf', 'audio', 'other')),
  created_at timestamptz default now()
);

-- Blogs Table (게시글 저장소)
create table blogs (
  id uuid default uuid_generate_v4() primary key,
  slug text not null unique,
  title text not null,
  content jsonb not null default '{}'::jsonb, -- {"html": "<p>...</p>"} 형식으로 저장
  cover_asset_id uuid references assets(id), -- Assets 테이블의 ID를 참조
  published boolean not null default true,
  published_at date,
  created_at timestamptz default now()
);

create table works (
  id uuid default uuid_generate_v4() primary key,
  slug text not null unique,
  title text not null,
  excerpt text not null default '',
  content jsonb not null default '{}'::jsonb,
  thumbnail_asset_id uuid references assets(id),
  year int,
  category text,
  tags text[] default array[]::text[],
  published boolean not null default true,
  published_at date,
  created_at timestamptz default now(),
  updated_at timestamptz default now()
);
create index works_published_idx on works (published, year, published_at);

# Step-by-Step Implementation Guide
작성해 줄 파이썬 코드(migrate.py)의 로직은 다음과 같아야 해:

1. **Setup**: `notion-client`, `supabase`, `python-dotenv`, `python-slugify` 라이브러리 설정.
2. **Fetch**: Notion에서 `created_time` 필터로 페이지 검색.
3. **Local Snapshot (Phase 1)**: 모든 페이지 데이터를 `data/[slug]/content.json`에 저장하고 이미지를 로컬로 다운로드.
4. **Image Processor**: 
   - `BackgroundDownloader`를 통해 이미지를 병렬로 다운로드.
   - Supabase Storage 'images' 버킷에 업로드 후 `assets` 테이블 메타데이터 등록.
5. **Content Processor (HTML Conversion)**:
   - `notion_to_html.py` 모듈을 사용하여 블록을 시맨틱 HTML로 변환.
   - 변환 과정에서 `redact_secrets`를 호출하여 민감한 API Key(GPT, Notion 등)를 마스킹.
   - 본문 내 이미지는 Supabase Public URL로 교체하여 저장.
6. **Supabase Sync (Phase 2)**:
   - `--mode` (all, crawl, sync) 지원.
   - `--skip-existing` 지원 (로컬 파일 또는 Supabase DB 존재 시 건너뛰기).
   - 최종 데이터를 `blogs` 테이블에 `{"html": "..."}` 스키마로 UPSERT.

위 요구사항을 만족하는 완벽한 Python 코드를 작성해 줘. 에러 처리를 포함해서 바로 실행 가능하도록 만들어 줘.