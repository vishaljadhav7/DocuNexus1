# DocuNexus ([Demo](https://drive.google.com/file/d/1vF_VEiksUj3EZwPh__EMlnwX2eOQLgD4/view))

Upload a PDF contract, ask questions about it in plain English, and get a structured AI-powered analysis — risks, opportunities, key clauses, financial terms, and more.

---

## Features

- **PDF Upload & Async Processing** — Upload a contract; the system parses, chunks, and summarizes it in the background via Celery. The upload endpoint returns immediately.
- **Hybrid RAG Querying** — Ask questions against your document. Each question runs a semantic (dense) search and a BM25 keyword search in Pinecone, both limited to that document. The results are merged with reciprocal rank fusion, then a reranker model picks the 5 best chunks. Answers are grounded in those chunks, not generic LLM output.
- **Contract Analysis** — Generates a structured analysis covering contract type, overall score, risks, opportunities, key clauses, legal compliance, negotiation points, financial terms, and compensation structure.
- **Secure Auth** — JWT access/refresh token pair. Sign-out is immediately effective via Redis JTI blacklist; refresh tokens are single-use.

---

## Tech Stack

### Backend
| | |
|---|---|
| **FastAPI** | Async Python API framework — ASGI-native, Pydantic validation at the boundary, composable dependency injection |
| **PostgreSQL** | Primary datastore — relational schema with JSONB for chunk metadata and contract insights |
| **SQLAlchemy 2.0** | Async ORM (`asyncpg` driver), `lazy="noload"` on all relationships to prevent implicit queries |
| **Alembic** | Versioned async database migrations |
| **Celery + Redis** | Background task queue for document processing pipeline; Redis also handles token blacklisting and refresh token storage |
| **Google Gemini** | LLM (`gemini-2.5-flash-lite`) for summarization and contract analysis; embeddings (`gemini-embedding-2`, 768 dimensions) |
| **Pinecone** | Vector database (Documents API): one index with a dense `embedding` field (cosine) and a BM25 full-text `text` field, metadata filtering by `document_id`, and hosted reranking (`bge-reranker-v2-m3`) |
| **Cloudinary** | Cloud storage for uploaded PDFs |
| **Unstructured.io** | PDF parsing and title-based chunking |

### Frontend
| | |
|---|---|
| **React 19 + TypeScript** | UI layer, built and bundled with Vite |
| **Redux Toolkit** | Global client state — authenticated user identity and access token via `userSlice` |
| **RTK Query** | Server cache layer — request deduplication, tag-based surgical cache invalidation, automatic Bearer token injection via `prepareHeaders` |
| **React Router v7** | Client-side routing with `ProtectedRoute` and `RedirectRoute` guard components |
| **Tailwind CSS v4** | Utility-first styling |
| **shadcn/ui + Radix UI** | Accessible component primitives |
| **React Hook Form + Zod** | Form state management with schema validation |
| **Framer Motion** | Animations |

---

## Architecture & Complete Flow

### 1. System Overview

```
 BROWSER (React 19 + TypeScript)                       BACKEND (FastAPI)
 +-------------------------------+                  +-----------------------------------+
 | Pages: SignIn/SignUp,         |   HTTPS + JSON   | AuthMiddleware (JWT + Redis)      |
 | Dashboard, Document page      | ---------------> | Routers: auth, documents, queries |
 | Redux userSlice (user, token) |                  | Services -> Repositories          |
 | RTK Query (cache + tags)      | <--------------- | Global exception handling         |
 +-------------------------------+                  +--+---------+---------+-------+----+
                                                       |         |         |       |
                                                       v         v         v       v
                                                  PostgreSQL   Redis    Celery   External:
                                                  users,       tokens,  worker   Cloudinary,
                                                  documents,   revoke   (async)  Unstructured,
                                                  chunks,      list,             Gemini,
                                                  queries      broker            Pinecone
```

### 2. Authentication Flow

```
 [Frontend]                                   [Backend]
 SignIn form (Zod validation)
   |  POST /sign_in {email, password}
   +-----------------------------------> verify password (bcrypt, salted hash)
                                          create access JWT (15 min, has jti)
                                          create refresh JWT (7 days)
                                          Redis: refresh:{user_id} = refresh jti (TTL 7d)
   <-----------------------------------  body: access_token
                                          cookie: refresh_token (HttpOnly, Path=/api/v1/refresh)
 addUser() -> Redux stores user + token
 ProtectedRoute lets the user in
   |
 every RTK Query call: header "Authorization: bearer <access_token>" (prepareHeaders)
   +-----------------------------------> AuthMiddleware on /me, /sign_out,
                                          /documents, /contracts:
                                           1. verify signature + expiry
                                           2. Redis blacklist:{jti} exists? -> 401
                                           3. set request.state.user_id / jti
 Refresh
   |  POST /refresh (cookie)
   +-----------------------------------> GETDEL refresh:{user_id} (read + delete in one step)
                                          jti matches? -> issue a new token pair
                                          missing or different jti -> 401, sign in again
 Sign out
   |  POST /sign_out
   +-----------------------------------> delete refresh:{user_id}
                                          blacklist:{jti} = 1 (TTL = remaining token life)
                                          clear the refresh cookie
```

### 3. Upload and Ingestion (Frontend and Backend)

```
 [Frontend]
 Dashboard -> FileUploadCard
   - checks type is PDF and size is under the limit
   - POST /documents (multipart/form-data, field "doc_file")
   - RTK Query invalidates the "Documents" tag -> document list refetches
        |
        v
 [Backend: request path, returns immediately]
 DocumentService.process_upload
   1. validate file, check size
   2. upload the PDF to Cloudinary
   3. insert a Document row in Postgres (status: uploaded)
   4. process_document_task.delay(document_id) -> task goes to Redis (Celery broker)
   5. respond right away: "Processing in background"
        |
        v
 [Backend: Celery worker, process_document]
   status = processing
   |
   v
 +-------------------------------------------------------------------+
 | PARSE  (Unstructured, strategy "fast")                            |
 | download the PDF from Cloudinary -> elements (text, tables, images)|
 +-------------------------------------------------------------------+
   |
   v
 +-------------------------------------------------------------------+
 | TITLE-AWARE CHUNKING  (chunk_by_title)                            |
 | new chunk at each section title; max 3000 chars, soft limit 2400; |
 | chunks under 500 chars merged; no overlap; each chunk keeps its   |
 | original elements                                                 |
 +-------------------------------------------------------------------+
   |
   v
 +-------------------------------------------------------------------+
 | GEMINI  (per chunk)                                               |
 | read text + tables + images -> summary -> embedding (768 dims)    |
 | (the embedding is made from the SUMMARY)                          |
 +-------------------------------------------------------------------+
   |
   +--------------------------+------------------------------+
   v                                                         v
 +-------------------------------------+     +----------------------------------+
 | PINECONE (upsert, batches of 50)    |     | POSTGRES  document_chunks        |
 |  _id        = embedding_id          |     |  embedding_id (same id)          |
 |  embedding  = summary vector        |     |  content  (raw text, tables,     |
 |  text       = ORIGINAL chunk text   |     |            images; JSONB)        |
 |  document_id, user_id               |     |  summary                         |
 +-------------------------------------+     +----------------------------------+
   |
   v
 status = completed
 (on error: status = failed + error_message; DB, vector and parsing errors are retried)
```

Pinecone is written first, then the chunk rows in Postgres.

### 4. Question Answering: Hybrid Search + Rerank (Two-Stage Retrieval)

```
 [Frontend]
 Document page -> user types a question
   - useQueryDocumentMutation: POST /contracts/queries {query_text, document_id}
   - on success the "Queries" tag is invalidated -> history refetches
        |
        v
 [Backend]
 AuthMiddleware (see section 2) -> QueryService.process_contract_query
   1. verify the user owns document_id (404 if not)
   2. Gemini embeds the question (768 dims)
   3. filter = { document_id == X }          <- METADATA FILTER
        |
 =======|============ STAGE 1: HYBRID SEARCH (recall) ==================
        +----------------------------------+
        | (both run at the same time)      |
        v                                  v
 +---------------------------+   +--------------------------------+
 | DENSE SEARCH (semantic)   |   | BM25 KEYWORD SEARCH            |
 | field: embedding          |   | field: text (original chunk)   |
 | metric: cosine            |   | stemming + stop words, English |
 | filter + top_k = 20       |   | filter + top_k = 20            |
 +---------------------------+   +--------------------------------+
        |  ranked list 1                   |  ranked list 2
        +----------------+-----------------+
                         v
 +-------------------------------------------------------------+
 | RECIPROCAL RANK FUSION (k = 60)                             |
 | score(chunk) = sum over lists of 1 / (60 + rank)            |
 | chunks found by both searches rise to the top               |
 | keep the top 20 candidates                                  |
 +-------------------------------------------------------------+
                         |
 ========================|=== STAGE 2: RERANK (precision) ==========
                         v
 +-------------------------------------------------------------+
 | RERANKER: Pinecone hosted model  bge-reranker-v2-m3         |
 | scores (question, chunk text) for each of the 20 candidates |
 | keep top_n = 5                                              |
 | if the reranker fails: first 5 of the fused list            |
 +-------------------------------------------------------------+
                         |  5 embedding_ids
                         v
   4. Postgres: load those chunks' summaries
   5. build context + prompt
   6. Gemini (gemini-2.5-flash-lite) writes the answer from that context only
   7. save the question and answer in Postgres (queries table)
                         |
                         v
 [Frontend] answer appears in the document's query history
```

| Step | Top-k |
| --- | --- |
| Dense search | 20 |
| BM25 search | 20 |
| After rank fusion | 20 |
| After rerank | 5 |

**How rank fusion combines the two lists** (example, k = 60)

```
 DENSE list      BM25 list
 1. A            1. B
 2. B            2. E
 3. C            3. A
 4. D

 Score = 1/(60 + rank), rank counted from 1

 A : 1/61 + 1/63 = 0.03227
 B : 1/62 + 1/61 = 0.03252   <- first
 C : 1/63        = 0.01587
 D : 1/64        = 0.01562
 E : 1/62        = 0.01613

 Fused order:  B, A, E, C, D
```

Only the rank position matters, not the raw scores, because cosine similarity and BM25 scores are on different scales.

Each step works on different text: the dense search uses the meaning of the chunk summary, BM25 and the reranker use the original chunk text, and Gemini answers from the chunk summaries.

### 5. Processing Status

```
 uploaded -> processing -> completed
                       \-> failed (error_message saved)
```

The frontend asks `GET /documents/{id}/status` and refetches the document once the status is `completed`.

---

## Getting Started

### Prerequisites
- Python 3.11+, PostgreSQL, Redis
- Node.js 18+
- [uv](https://docs.astral.sh/uv/) package manager
- A Pinecone account and API key

### Backend Setup

```bash
cd server
uv sync

cp .env.example .env
# Fill in environment variables (see below)

alembic upgrade head
uvicorn app.main:app --reload --port 8000

# In a separate terminal
celery -A app.celery_app worker --loglevel=info --pool=solo
```

> Requires `pinecone>=10`. On first start the app creates the Pinecone index (named by `PINECONE_INDEX_NAME`) with its schema: a BM25 `text` field and a 768-dimension cosine `embedding` field. Documents processed before this index existed must be re-uploaded or backfilled. Newly processed documents can take a moment to become searchable.

### Frontend Setup

```bash
cd client
npm install
npm run dev
```

### Environment Variables

```env
SECRET_KEY=
ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=15
REFRESH_TOKEN_EXPIRE_DAYS=7

DATABASE_URL=postgresql+asyncpg://user:password@localhost/docunexus
REDIS_URL=redis://localhost:6379/0
REDIS_PREFIX=docunexus:

GEMINI_API_KEY=
GEMINI_MODEL=gemini-2.5-flash-lite
GEMINI_EMBEDDING_MODEL=gemini-embedding-2

PINECONE_API_KEY=
PINECONE_INDEX_NAME=          # a new index name; created automatically on first start
PINECONE_ENVIRONMENT=         # legacy: not used when creating the index

CLOUDINARY_CLOUD_NAME=
CLOUDINARY_API_KEY=
CLOUDINARY_API_SECRET=

CELERY_BROKER_URL=redis://localhost:6379/1
CELERY_RESULT_BACKEND=redis://localhost:6379/2
REDIS_PREFIX_CELERY=celery:

# Used by the first chunking pass; the final title-based pass uses 3000 / 2400 / 500 characters
CHUNK_SIZE=500
CHUNK_OVERLAP=50

# Optional: only used if you switch to the hosted Unstructured API service
UNSTRUCTURED_API_KEY=
UNSTRUCTURED_API_URL=
UNSTRUCTURED_STRATEGY=fast
```

---

## API Reference

### Auth — `/api/v1`

#### `POST /sign_up`
Register a new user.
```json
{
  "email": "user@example.com",
  "username": "johndoe",
  "password": "SecurePass123!"
}
```
Returns `UserResponse` with `201`.

---

#### `POST /sign_in`
Sign in. Returns access token in body; sets `refresh_token` as an `HttpOnly` cookie scoped to `/api/v1/refresh`.
```json
{
  "email": "user@example.com",
  "password": "SecurePass123!"
}
```
Returns `UserSignInResponse`:
```json
{
  "id": "...",
  "email": "...",
  "username": "...",
  "access_token": "...",
  "token_type": "bearer",
  "expires_in": 900,
  "created_at": "..."
}
```

---

#### `POST /sign_out`
Revoke access token. Requires `Authorization: Bearer <token>`. Clears the refresh token cookie.

---

#### `POST /refresh`
Rotate token pair using the `refresh_token` cookie. Returns a new `access_token`. Refresh tokens are single-use: a missing or mismatched token returns `401` and the user must sign in again.

---

#### `GET /me`
Returns the authenticated user's profile.

---

### Documents — `/api/v1/documents`

All document routes require `Authorization: Bearer <token>`.

#### `POST /`
Upload a PDF. Accepts `multipart/form-data` with field `doc_file`.

Returns `DocumentUploadResponse`:
```json
{
  "document_id": "...",
  "filename": "contract.pdf",
  "cloudinary_url": "...",
  "processing_status": "processing",
  "insights_available": false,
  "created_at": "...",
  "message": "Document uploaded successfully. Processing in background."
}
```

---

#### `GET /`
List all documents for the authenticated user. Returns `DocumentListResponse`.

---

#### `GET /{document_id}`
Get a single document's details. Returns `DocumentListItem`.

---

#### `GET /{document_id}/status`
Poll document processing status. Returns:
```json
{
  "document_id": "...",
  "processing_status": "processing | completed | failed",
  "error_message": null
}
```

---

#### `POST /{document_id}/analyze`
Generate structured contract insights. Document must have `processing_status: completed`. Idempotent — returns `400` if insights already exist.

Returns `ContractAnalysisResponse`:
```json
{
  "document_id": "...",
  "insights": {
    "contract_type": "Employment",
    "overall_score": 74,
    "summary": "...",
    "risks": [{ "risk": "...", "risk_details": "...", "severity": "HIGH" }],
    "opportunities": [{ "opportunity": "...", "opportunity_details": "...", "impact": "MEDIUM" }],
    "recommendations": ["..."],
    "key_clauses": ["..."],
    "legal_compliance": "...",
    "negotiation_points": ["..."],
    "contract_duration": "...",
    "termination_conditions": "...",
    "financial_terms": { "description": "...", "details": ["..."] },
    "compensation_structure": { "base_salary": "...", "bonuses": null, "equity": null, "other_benefits": null },
    "performance_metrics": ["..."]
  }
}
```

---

#### `DELETE /{document_id}`
Delete a document and its chunks, queries and insights from the database.

---

### Queries — `/api/v1/contracts`

#### `POST /queries`
Submit a natural language question against a document. The question goes through hybrid search (dense + BM25, filtered to the document), rank fusion and reranking before the answer is generated.
```json
{
  "query_text": "What are the termination conditions?",
  "document_id": "..."
}
```
Returns `QueryResponseDTO`:
```json
{
  "id": "...",
  "query_text": "...",
  "response_text": "...",
  "confidence_score": null,
  "created_at": "..."
}
```

---

#### `GET /queries?document_id={id}`
Fetch all queries for a document, ordered by most recent.

---

## Project Structure

```
server/
├── app/
│   ├── api/v1/          # Route handlers (auth, document, query)
│   ├── services/        # Business logic (document, query, Gemini, Pinecone, Unstructured, auth)
│   ├── repositories/    # Database access layer
│   ├── models/          # SQLAlchemy models
│   ├── schemas/         # Pydantic request/response models
│   ├── tasks/           # Celery background tasks
│   ├── core/            # Config, database, exceptions, middleware
│   └── utils/           # Prompts and helpers
└── alembic/             # Database migrations

client/
├── src/
│   ├── app-store/       # Redux store, userSlice, RTK Query API slice
│   ├── components/      # UI components (shadcn/ui based)
│   ├── pages/           # Route-level page components
│   └── routes/          # Router config with guard components
```

---

## Known Limitations

- **Scanned PDFs.** Parsing uses Unstructured's `fast` strategy, which is rule-based text extraction and is not recommended for image-based files, so scanned PDFs produce little or no text.
- **One session per user.** Only one refresh token is stored per user, so signing in on a second device replaces the first session's refresh token.
- **Older documents.** Documents processed before the hybrid-search index was created need to be re-uploaded or backfilled before they can be searched.

---

## Interactive Docs

`http://localhost:8000/docs` — Swagger UI auto-generated by FastAPI.