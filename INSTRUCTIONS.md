# Role
너는 Python 백엔드 엔지니어이자 데이터 마이그레이션 전문가야.

# Objective
현재 연결된 Notion MCP를 통해 나의 Notion 워크스페이스에서 특정 날짜 이후의 게시글 데이터를 가져와서, 나의 Supabase 데이터베이스로 마이그레이션하는 Python 스크립트를 작성해줘.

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

3. **Critical Requirement (Image Handling)**:
   - Notion API가 주는 이미지 URL은 1시간 뒤 만료됨.
   - 따라서 스크립트는 반드시 이미지를 다운로드 -> Supabase Storage에 업로드 -> 반환된 Public URL을 사용해야 함.
   - 업로드된 이미지는 아래 제공하는 `assets` 테이블에도 메타데이터를 등록해야 함.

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
  content jsonb not null default '{}'::jsonb, -- Notion Block 리스트가 JSON으로 들어감
  cover_asset_id uuid references assets(id), -- Assets 테이블의 ID를 참조
  published boolean not null default true,
  published_at date,
  created_at timestamptz default now()
);

# Step-by-Step Implementation Guide
작성해 줄 파이썬 코드(migrate.py)의 로직은 다음과 같아야 해:

Setup: notion-client, supabase 라이브러리 사용 설정.

Fetch: Notion에서 created_time >= start_date and created_time <= end_date 필터로 페이지 검색.

Image Processor 함수 구현:

입력: 이미지 URL

동작: 이미지 다운로드 -> Supabase Storage 'images' 버킷에 업로드 -> assets 테이블에 메타데이터 INSERT -> asset_id 반환.

Content Processor:

페이지의 Block들을 순회하며 image 타입의 블록을 찾음.

위 Image Processor를 사용하여 이미지를 Supabase에 올리고, Block 데이터 내의 url을 Supabase의 영구적인 URL로 교체 (또는 asset_id 추가).

Insert Blog:

커버 이미지가 있다면 Image Processor로 처리하여 cover_asset_id 확보.

제목, Slug(python-slugify 사용), 처리된 Content(JSON), cover_asset_id를 blogs 테이블에 INSERT.

동시에 notion에서 다운 받은 내용들은 Local에도 저장이 되어야 해 

위 요구사항을 만족하는 완벽한 Python 코드를 작성해 줘. 에러 처리를 포함해서 바로 실행 가능하도록 만들어 줘.