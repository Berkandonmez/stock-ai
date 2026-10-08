import asyncio
from datetime import datetime,date,timezone
from contextlib import asynccontextmanager
import math
from typing import Literal

import httpx
from fastapi import (
    FastAPI,
    Depends,
    HTTPException,
    Query
)
from fastapi.middleware.cors import (
    CORSMiddleware
)
from pydantic import BaseModel, Field
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from sqlalchemy import text

from database.connection import (
    SessionLocal,
    engine
)
from app_settings import IS_PRODUCTION, CORS_ORIGINS, ALLOWED_HOSTS
from providers.kap_company_provider import (
    kap_company_provider
)
from repositories.disclosure_repository import (
    disclosure_repository
)
from services.company_catalog_monitor_service import (
    company_catalog_monitor_service
)
from services.company_service import (
    company_service
)
from services.company_sync_service import (
    company_sync_service
)
from services.device_token_service import (
    device_token_service
)
from services.disclosure_service import (
    disclosure_service
)
from services.kap_monitor_service import (
    kap_monitor_service
)
from services.kap_service import (
    kap_service,
    KapDataError
)
from services.notification_service import (
    notification_service
)
from services.stock_async_service import (
    stock_sync_service,
    SyncInProgressError,
    SyncDeadlineError,
)
from services.watchlist_service import (
    watchlist_service
)
from services.stock_audit_service import (
    stock_audit_service
)

from services.llm_service import llm_service

from services.stock_ai_service import stock_ai_service

from services.disclosure_analysis_service import disclosure_analysis_service

from services.financial_report_service import financial_report_service

from services.financial_report_sync_service import financial_report_sync_service

from repositories.financial_report_repository import financial_report_repository

from services.money_format_service import (
    money_format_service
)

from services.exchange_rate_service import (
    exchange_rate_service
)
from services.contract_comparison_service import (
    contract_comparison_service
)

from services.disclosure_content_service import (
    disclosure_content_service
)
from repositories.disclosure_content_repository import (
    disclosure_content_repository
)

from services.text_chunk_service import text_chunk_service

from services.disclosure_chunk_service import (
    disclosure_chunk_service
)

from services.embedding_service import embedding_service

from services.disclosure_embedding_service import disclosure_embedding_service

from services.disclosure_search_service import (
    disclosure_search_service
)
from services.stock_search_service import stock_search_service

from services.stock_rag_service import (
    stock_rag_service
)

from services.disclosure_index_service import (
    disclosure_index_service
)
from services.stock_index_service import (
    stock_index_service
)

from services.question_planner_service import (
    question_planner_service
)
from services.stock_question_service import (
    stock_question_service
)
from services.financial_comparison_service import (
    financial_comparison_service
)
from services.financial_table_service import financial_table_service

from services.financial_summary_service import (
    financial_summary_service,
)
from routers.auth import (
    router as auth_router,
    require_auth,
    require_admin,
    require_user_owner,
    limit_stock_sync,
)

@asynccontextmanager
async def lifespan(app: FastAPI):

    kap_monitor_task = asyncio.create_task(
        kap_monitor_service.run()
    )

    company_catalog_task = asyncio.create_task(
        company_catalog_monitor_service.run()
    )

    push_delivery_task = asyncio.create_task(
        notification_service.run_delivery_queue()
    )

    background_tasks = [
        kap_monitor_task,
        company_catalog_task,
        push_delivery_task,
    ]

    try:
        yield

    finally:
        for task in background_tasks:
            task.cancel()

        await asyncio.gather(
            *background_tasks,
            return_exceptions=True
        )


app = FastAPI(
    title="Stock AI API",
    version="0.1.0",
    lifespan=lifespan,
    docs_url=None if IS_PRODUCTION else "/docs",
    redoc_url=None if IS_PRODUCTION else "/redoc",
    openapi_url=None if IS_PRODUCTION else "/openapi.json",
)

app.include_router(auth_router)


app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"]
)

if IS_PRODUCTION:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)


class KapItem(BaseModel):
    publish_date: datetime | None = None
    disclosure_index: int | None = None
    stock_code: str | None = None
    company_title: str | None = None
    title: str | None = None
    summary: str | None = None
    source_type: str | None = None
    disclosure_class: str | None = None

    
class KapResponse(BaseModel):
    symbol: str
    count: int
    kaps: list[KapItem]
    last_kap_sync_at: datetime | None = None


class UserCreate(BaseModel):
    email: str


class WatchlistAdd(BaseModel):
    symbol: str


class DeviceTokenCreate(BaseModel):
    token: str = Field(min_length=1, max_length=4096)

class AIPromptRequest(BaseModel):
    prompt: str

class StockAiQuestionRequest(BaseModel):
    question: str

class CurrencyConversionRequest(BaseModel):
    amount: str
    currency: str
    published_at: datetime

class EmbeddingTestRequest(BaseModel):
    text: str
    input_type: Literal["document", "query"] = "query"
    title: str | None = None

class DisclosureSearchRequest(BaseModel):
    question: str = Field(
        min_length=1,
        max_length=4000
    )

    top_k: int = Field(
        default=3,
        ge=1,
        le=10
    )


@app.get("/")
async def home():

    return {
        "message": "Welcome to the Stock AI API!"
    }


@app.get("/database/status",
    dependencies=[Depends(require_admin)],
)
async def database_status():

    async with engine.connect() as connection:

        result = await connection.execute(
            text("SELECT 1")
        )

        value = result.scalar()

    return {
        "database_status": "connected",
        "test_value": value
    }


@app.get("/stocks")
async def get_stocks(
    limit: int = Query(
        default=100,
        ge=1,
        le=1000
    )
):

    async with SessionLocal() as session:
        stocks = await company_service.get_all(
            session=session,
            limit=limit
        )

    return {
        "count": len(stocks),
        "stocks": stocks
    }


@app.get("/stocks/search")
async def search_stocks(
    q: str,
    limit: int = Query(
        default=20,
        ge=1,
        le=100
    )
):

    async with SessionLocal() as session:
        stocks = await company_service.search(
            session=session,
            query=q,
            limit=limit
        )

    return {
        "query": q,
        "count": len(stocks),
        "stocks": stocks
    }


@app.get(
    "/stocks/{symbol}/kaps",
    response_model=KapResponse
)
@app.get(
    "/stokcs/{symbol}/kaps",
    response_model=KapResponse,
    include_in_schema=False
)
async def get_kaps(
    symbol: str,
    limit: int = Query(
        default=10,
        ge=1,
        le=100
    )
):

    symbol = symbol.strip().upper()

    async with SessionLocal() as session:

        stock = (
            await disclosure_repository
            .get_stock_by_symbol(
                session=session,
                symbol=symbol
            )
        )

        if stock is None:
            raise HTTPException(
                status_code=404,
                detail=(
                    "Aktif hisse "
                    "bulunamadı."
                )
            )

        disclosures = (
            await disclosure_service
            .get_saved_disclosures(
                session=session,
                symbol=symbol,
                limit=limit
            )
        )

    return {
        "symbol": symbol,
        "count": len(disclosures),
        "kaps": disclosures,
        "last_kap_sync_at": stock.last_kap_sync_at
    }


@app.post("/stocks/{symbol}/kaps/sync",
    dependencies=[Depends(limit_stock_sync)],
)
async def sync_stock_kaps(
    symbol: str
):

    try:
        return await stock_sync_service.sync_symbol(
            symbol
        )

    except SyncInProgressError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error

    except SyncDeadlineError as error:
        raise HTTPException(status_code=504, detail=str(error)) from error

    except KapDataError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error

    except ValueError as error:
        raise HTTPException(
            status_code=404,
            detail=str(error)
        ) from error

    except httpx.TimeoutException as error:
        raise HTTPException(
            status_code=504,
            detail="KAP sunucusu zaman aşımına ugradı."
        )from error
    except httpx.HTTPStatusError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "KAP sunucusu hatalı cevap verdi:"
                f"{error.response.status_code}"
            )
        )from error
    except httpx.RequestError as error:
        raise HTTPException(
            status_code=503,
            detail="KAP sunucusuna bağlanılamadı."
        )from error


@app.get("/stocks/{symbol}")
async def get_stock(
    symbol: str
):

    async with SessionLocal() as session:
        stock = await company_service.get_by_symbol(
            session=session,
            symbol=symbol
        )

    if stock is None:
        raise HTTPException(
            status_code=404,
            detail="Aktif hisse bulunamadı."
        )

    return stock


@app.get("/companies")
async def get_companies(
    limit: int = Query(
        default=100,
        ge=1,
        le=1000
    )
):

    async with SessionLocal() as session:
        companies = await company_service.get_all(
            session=session,
            limit=limit
        )

    return {
        "count": len(companies),
        "companies": companies
    }


@app.get("/companies/search")
async def search_companies(
    q: str,
    limit: int = Query(
        default=20,
        ge=1,
        le=100
    )
):

    async with SessionLocal() as session:
        companies = await company_service.search(
            session=session,
            query=q,
            limit=limit
        )

    return {
        "query": q,
        "count": len(companies),
        "companies": companies
    }


@app.post("/companies/sync",
    dependencies=[Depends(require_admin)],
)
async def sync_companies():

    try:
        async with SessionLocal() as session:
            result = await company_sync_service.sync(
                session=session
            )

        return {
            "message": (
                "Şirket ve hisse senkronizasyonu "
                "tamamlandı."
            ),
            **result
        }

    except ValueError as error:
        raise HTTPException(
            status_code=502,
            detail=str(error)
        ) from error

    except httpx.TimeoutException as error:
        raise HTTPException(
            status_code=504,
            detail=(
                "KAP Pazarlar isteği zaman "
                "aşımına uğradı."
            )
        ) from error

    except httpx.HTTPStatusError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "KAP Pazarlar HTTP hatası: "
                f"{error.response.status_code}"
            )
        ) from error

    except httpx.RequestError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "KAP Pazarlar sayfasına "
                "bağlanılamadı."
            )
        ) from error


@app.get("/companies/{symbol}")
async def get_company(
    symbol: str
):

    async with SessionLocal() as session:
        company = await company_service.get_by_symbol(
            session=session,
            symbol=symbol
        )

    if company is None:
        raise HTTPException(
            status_code=404,
            detail="Aktif hisse bulunamadı."
        )

    return company


@app.get("/kap/status",
    dependencies=[Depends(require_admin)],
)
async def kap_status():

    try:
        status_code = (
            await kap_service.check_connection()
        )

        return {
            "kap_status": status_code
        }

    except httpx.TimeoutException as error:
        raise HTTPException(
            status_code=504,
            detail=(
                "KAP bağlantısı zaman aşımına "
                "uğradı."
            )
        ) from error

    except httpx.HTTPStatusError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "KAP HTTP hatası: "
                f"{error.response.status_code}"
            )
        ) from error

    except httpx.RequestError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "KAP servisine bağlanılamadı."
            )
        ) from error


@app.get("/kap/{symbol}/raw",
    dependencies=[Depends(require_admin)],
)
async def get_kap_raw(
    symbol: str
):

    symbol = symbol.strip().upper()

    try:
        html = (
            await kap_service
            .get_disclosure_page(symbol)
        )

    except httpx.TimeoutException as error:
        raise HTTPException(
            status_code=504,
            detail=(
                "KAP isteği zaman aşımına "
                "uğradı."
            )
        ) from error

    except httpx.HTTPStatusError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "KAP HTTP hatası: "
                f"{error.response.status_code}"
            )
        ) from error

    except httpx.RequestError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "KAP servisine bağlanılamadı."
            )
        ) from error

    if html is None:
        raise HTTPException(
            status_code=404,
            detail=(
                "Bu hisse için KAP "
                "eşleşmesi bulunamadı."
            )
        )

    page_text = kap_service.parse_page_text(
        html
    )

    return {
        "symbol": symbol,
        "html_length": len(html),
        "text_length": len(page_text),
        "text_preview": page_text[:2000]
    }


@app.get("/kap/{symbol}/inspect",
    dependencies=[Depends(require_admin)],
)
async def inspect_kap(
    symbol: str
):

    symbol = symbol.strip().upper()

    html = await kap_service.get_disclosure_page(
        symbol
    )

    if html is None:
        raise HTTPException(
            status_code=404,
            detail=(
                "Bu hisse için KAP "
                "eşleşmesi bulunamadı."
            )
        )

    result = (
        kap_service
        .inspect_disclosure_structure(html)
    )

    if result is None:
        raise HTTPException(
            status_code=404,
            detail=(
                "Örnek KAP bildirimi HTML "
                "içinde bulunamadı."
            )
        )

    return result


@app.get("/kap/{symbol}/inspect-data",
    dependencies=[Depends(require_admin)],
)
async def inspect_kap_data(
    symbol: str
):

    symbol = symbol.strip().upper()

    html = await kap_service.get_disclosure_page(
        symbol
    )

    if html is None:
        raise HTTPException(
            status_code=404,
            detail=(
                "Bu hisse için KAP "
                "eşleşmesi bulunamadı."
            )
        )

    result = (
        kap_service
        .inspect_embedded_data(html)
    )

    if result is None:
        raise HTTPException(
            status_code=404,
            detail=(
                "Gömülü bildirim verisi "
                "bulunamadı."
            )
        )

    return result


@app.get("/kap/{symbol}/flight-data",
    dependencies=[Depends(require_admin)],
)
async def get_flight_data(
    symbol: str
):

    symbol = symbol.strip().upper()

    html = await kap_service.get_disclosure_page(
        symbol
    )

    if html is None:
        raise HTTPException(
            status_code=404,
            detail="KAP eşleşmesi bulunamadı."
        )

    data = kap_service.extract_next_data(
        html,
        symbol
    )

    if data is None:
        raise HTTPException(
            status_code=404,
            detail="Next.js verisi bulunamadı."
        )

    return {
        "type": str(type(data)),
        "length": len(data),
        "preview": str(data)[:3000]
    }


@app.get("/kap/{symbol}/parsed",
    dependencies=[Depends(require_admin)],
)
async def get_parsed_kaps(
    symbol: str
):

    symbol = symbol.strip().upper()

    html = await kap_service.get_disclosure_page(
        symbol
    )

    if html is None:
        raise HTTPException(
            status_code=404,
            detail="KAP eşleşmesi bulunamadı."
        )

    flight_data = kap_service.extract_next_data(
        html,
        symbol
    )

    if flight_data is None:
        raise HTTPException(
            status_code=404,
            detail="Next.js verisi bulunamadı."
        )

    disclosures = (
        kap_service.extract_disclosures(
            flight_data,
            symbol
        )
    )

    member_id = kap_service.member_ids.get(
        symbol
    )

    if member_id is None:
        raise HTTPException(
            status_code=404,
            detail=(
                "Bu hisse için KAP member ID "
                "bulunamadı."
            )
        )

    async with SessionLocal() as session:
        save_result = (
            await disclosure_service
            .save_disclosures(
                session=session,
                symbol=symbol,
                kap_member_id=member_id,
                disclosures=disclosures
            )
        )

    return {
        "symbol": symbol,
        "count": len(disclosures),
        "new_count": save_result["new_count"],
        "disclosures": disclosures
    }


@app.get(
    "/database/disclosures/"
    "{disclosure_index}/exists",
    dependencies=[Depends(require_admin)],
)
async def check_disclosure_exists(
    disclosure_index: int
):

    async with SessionLocal() as session:

        disclosure = (
            await disclosure_repository
            .get_disclosure_by_index(
                session=session,
                disclosure_index=(
                    disclosure_index
                )
            )
        )

        exists = disclosure is not None

    return {
        "disclosure_index": disclosure_index,
        "exists": exists
    }


@app.get("/database/disclosures/{symbol}",
    dependencies=[Depends(require_admin)],
)
async def get_database_disclosures(
    symbol: str,
    limit: int = Query(
        default=50,
        ge=1,
        le=200
    )
):

    symbol = symbol.strip().upper()

    async with SessionLocal() as session:
        disclosures = (
            await disclosure_service
            .get_saved_disclosures(
                session=session,
                symbol=symbol,
                limit=limit
            )
        )

    return {
        "symbol": symbol,
        "count": len(disclosures),
        "disclosures": disclosures
    }


@app.post("/users", deprecated=True)
async def create_user(
    data: UserCreate
):

    raise HTTPException(
        status_code=410,
        detail="Şifresiz kayıt kapatıldı. /auth/register kullanın.",
    )


@app.post(
    "/users/{user_id}/watchlist",
    dependencies=[Depends(require_user_owner)],
)
async def add_to_watchlist(
    user_id: int,
    data: WatchlistAdd
):

    try:
        async with SessionLocal() as session:
            result = (
                await watchlist_service.add_symbol(
                    session=session,
                    user_id=user_id,
                    symbol=data.symbol
                )
            )

        return result

    except ValueError as error:
        raise HTTPException(
            status_code=404,
            detail=str(error)
        ) from error


@app.get(
    "/users/{user_id}/watchlist",
    dependencies=[Depends(require_user_owner)],
)
async def get_watchlist(
    user_id: int
):

    async with SessionLocal() as session:
        watchlist = (
            await watchlist_service
            .get_user_watchlist(
                session=session,
                user_id=user_id
            )
        )

    return {
        "user_id": user_id,
        "count": len(watchlist),
        "watchlist": watchlist
    }


@app.delete(
    "/users/{user_id}/watchlist/{symbol}",
    dependencies=[Depends(require_user_owner)],
)
async def remove_from_watchlist(
    user_id: int,
    symbol: str
):

    try:
        async with SessionLocal() as session:
            result = (
                await watchlist_service
                .remove_symbol(
                    session=session,
                    user_id=user_id,
                    symbol=symbol
                )
            )

        return result

    except ValueError as error:
        raise HTTPException(
            status_code=404,
            detail=str(error)
        ) from error


@app.post(
    "/users/{user_id}/device-tokens",
    dependencies=[Depends(require_user_owner)],
)
async def register_device_token(
    user_id: int,
    data: DeviceTokenCreate
):

    try:
        async with SessionLocal() as session:
            return await device_token_service.register_token(
                session=session, user_id=user_id, token=data.token
            )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@app.delete(
    "/users/{user_id}/device-tokens",
    dependencies=[Depends(require_user_owner)],
)
async def unregister_device_token(user_id: int, data: DeviceTokenCreate):
    async with SessionLocal() as session:
        return await device_token_service.unregister_token(
            session=session, user_id=user_id, token=data.token
        )


@app.get(
    "/users/{user_id}/notifications",
    dependencies=[Depends(require_user_owner)],
)
async def get_notifications(
    user_id: int,
    limit: int = Query(default=20, ge=1, le=100),
    before_id: int | None = Query(default=None, ge=1)
):
    try:
        return await notification_service.list_notifications(
            user_id=user_id,
            limit=limit,
            before_id=before_id
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@app.patch(
    "/users/{user_id}/notifications/{notification_id}/read",
    dependencies=[Depends(require_user_owner)],
)
async def read_notification(
    user_id: int,
    notification_id: int
):
    try:
        return await notification_service.mark_notification_read(
            user_id=user_id,
            notification_id=notification_id
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@app.post("/test/notification/{symbol}", deprecated=True)
async def test_notification(
    symbol: str
):

    raise HTTPException(
        status_code=410,
        detail="Herkese açık push test endpoint'i kapatıldı.",
    )


@app.get("/test/companies/source",
    dependencies=[Depends(require_admin)],
)
async def preview_company_source():

    try:
        stocks = (
            await kap_company_provider.fetch_stocks()
        )

    except httpx.TimeoutException as error:
        raise HTTPException(
            status_code=504,
            detail=(
                "KAP Pazarlar isteği zaman "
                "aşımına uğradı."
            )
        ) from error

    except httpx.HTTPStatusError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "KAP Pazarlar HTTP hatası: "
                f"{error.response.status_code}"
            )
        ) from error

    except httpx.RequestError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "KAP Pazarlar sayfasına "
                "bağlanılamadı."
            )
        ) from error

    if not stocks:
        raise HTTPException(
            status_code=502,
            detail=(
                "KAP Pazarlar sayfası indirildi "
                "ancak hisse kaydı "
                "ayrıştırılamadı."
            )
        )

    preview = [
        {
            "symbol": stock.symbol,
            "name": stock.name,
            "kap_member_id": (
                stock.kap_member_id
            ),
            "market": stock.market
        }
        for stock in stocks[:10]
    ]

    return {
        "count": len(stocks),
        "preview": preview
    }

@app.post("/audit/stocks/start",
    dependencies=[Depends(require_admin)],
)
async def start_stock_audit():

    return await stock_audit_service.start()


@app.get("/audit/stocks/status",
    dependencies=[Depends(require_admin)],
)
async def get_stock_audit_status():

    return stock_audit_service.get_status()



@app.post("/ai/test",
    dependencies=[Depends(require_admin)],
)
async def test_ai(
    data: AIPromptRequest
):

    prompt = data.prompt.strip()

    if not prompt:
        raise HTTPException(
            status_code=400,
            detail="Soru boş olamaz."
        )

    try:
        answer = await llm_service.generate(
            prompt=prompt
        )

    except httpx.TimeoutException as error:
        raise HTTPException(
            status_code=504,
            detail=(
                "Yapay zeka modeli zaman "
                "aşımına uğradı."
            )

        )from error

    except httpx.RequestError as error:
        raise HTTPException(
            status_code=503,
            detail=(
                "Ollama servisine "
                "bağlanılamadı."
            )
        )from error

    except httpx.HTTPStatusError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "Ollama hatalı cevap verdi: "
                f"{error.response.status_code}"
            )
        )from error

    return {
        "prompt": prompt,
        "answer": answer,
        "model":llm_service.model
    }


@app.post("/ai/stocks/{symbol}/ask",
    dependencies=[Depends(require_admin)],
)
async def ask_stock_ai(
    symbol: str,
    data: StockAiQuestionRequest
):
    question = data.question.strip()

    if not question:
        raise HTTPException(
            status_code=400,
            detail="Soru boş olamaz."
        )

    try:
        # Compatibility entry point: all public questions share one policy gate.
        return await stock_question_service.answer_question(
            symbol=symbol,
            question=question,
        )

    except ValueError as error:
        raise HTTPException(
            status_code=404,
            detail=str(error)
        )from error 

    except httpx.TimeoutException as error:
        raise HTTPException(
            status_code=504,
            detail=(
                "Yapay zeka modeli zaman "
                "aşımına uğradı."
            )
        )from error

    except httpx.HTTPStatusError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "LLM hatalı cevap verdi: "
                f"{error.response.status_code}"
            )
        )from error

    except httpx.RequestError as error:
        raise HTTPException(
            status_code=503,
            detail=(
                "LLM servisine " 
                "bağlanılamadı."
            )
        )from error
    except RuntimeError as error:
        raise HTTPException(
            status_code=502,
            detail=str(error)
        )from error

@app.get("/kap/disclosures/{disclosure_index}/detail")
async def get_disclosure_detail(disclosure_index: int):
    if disclosure_index <= 0:
        raise HTTPException(status_code=400, detail="Geçerli bildirim numarası gerekli.")

    async with SessionLocal() as session:
        disclosure = await disclosure_repository.get_disclosure_by_index(
            session=session,
            disclosure_index=disclosure_index
        )
        if disclosure is None:
            raise HTTPException(status_code=404, detail="Kayıtlı bildirim bulunamadı.")
        metadata = {
            "disclosure_index": disclosure.disclosure_index,
            "title": disclosure.title,
            "summary": disclosure.summary,
            "company_title": disclosure.company_title,
            "stock_code": disclosure.stock_code,
            "publish_date": disclosure.publish_date,
            "disclosure_class": disclosure.disclosure_class
        }

    # No open DB session while waiting for KAP, and no AI/analysis calls.
    try:
        async with asyncio.timeout(30):
            html = await kap_service.get_disclosure_detail_page(disclosure_index)
        content = kap_service.parse_readable_disclosure_detail(html, disclosure_index)
        structured = kap_service.parse_structured_disclosure_detail(html, disclosure_index)
    except (TimeoutError, httpx.TimeoutException) as error:
        raise HTTPException(status_code=504, detail="KAP detay isteği zaman aşımına uğradı.") from error
    except httpx.HTTPStatusError as error:
        raise HTTPException(status_code=502, detail="KAP detay sayfası alınamadı.") from error
    except httpx.RequestError as error:
        raise HTTPException(status_code=503, detail="KAP sunucusuna bağlanılamadı.") from error
    except KapDataError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error

    return {
        **metadata,
        "content": content,
        "content_format": "plain_text",
        **structured,
        "structured_content_version": 1,
        "content_fetched_at": datetime.now(timezone.utc),
        "source_url": f"https://www.kap.org.tr/tr/Bildirim/{disclosure_index}",
        "notice": "KAP kaynak içeriği gösterilir; AI yorumu değildir. Özgün düzen ve tüm ekler için KAP bağlantısını kullanabilirsiniz."
    }


@app.get(
    "/kap/disclosures/"
    "{disclosure_index}/detail-preview",
    dependencies=[Depends(require_admin)],
)

async def preview_disclosure_detail(
    disclosure_index: int
):
    try:
        html = (
            await kap_service
            .get_disclosure_detail_page(
                disclosure_index=(
                    disclosure_index
                )
            )
        )

        page_text = (
            kap_service
            .parse_disclosure_detail_text(
                html
            )
        )

        lines = page_text.splitlines()

        financial_matches = []

        for index, line in enumerate(lines):
            if any(
                keyword in line.casefold()
                for keyword in (
                    "hasılat",
                    "revenue",
                    "dönem karı",
                    "dönem kârı",
                    "profitloss",
                    "ana ortaklık"
                )
            ):
                financial_matches.append(
                    "\n".join(
                        lines[
                            max(0, index - 3):
                            index + 15
                        ]
                    )
                )


        embedded_data = (
            kap_service.inspect_embedded_data(
                html=html,
                keyword=(
                    "oda_ExplanationTextBlock"
                )
            )
        )

        detail_fields = (
            kap_service
            .parse_disclosure_detail_fields(
                html    
            )
        )

        is_new_business = any(
            line.strip().split("|", 1)[0]
            == "oda_NewBusinessRelationAbstract"
            for line in lines
        )

        normalized_fields = None
        analysis = None
        commentary = None

        if is_new_business:
            normalized_fields = (
                kap_service.normalize_new_business_fields(
                    detail_fields
                )
            )

            analysis = (
                disclosure_analysis_service
                .evaluate_new_business(
                    normalized_fields
                )
            )

            commentary = (
                await disclosure_analysis_service
                .generate_new_business_commentary(
                    normalized_fields=normalized_fields,
                    analysis=analysis
                )
            )

        income_marker = (
            "kap-fr_StatementOfProfitOrLoss"
            "AndOtherComprehensiveIncomeAbstract|"
        )

        income_position = page_text.find(
            income_marker
        )

        income_statement_preview = None
        financial_data = None

        financial_parse_error = None


        if income_position != -1:
            income_statement_preview = page_text[
                max(0, income_position - 1800):
                income_position + 1200
            ]

            try:
                financial_data = (
                    financial_report_service
                    .parse_income_statement(
                        page_text
                    )
                )

            except ValueError as error:
                financial_parse_error = str(error)

        financial_structure = (
            financial_table_service.preview_metrics(html)
        )

        normalized_financial_tables = (
            financial_table_service.normalize_metrics(
                structure=financial_structure,
                page_text=page_text,
            )
        )

        return {
            "disclosure_index": (
                disclosure_index
            ),
            "detail_url":(
                "https://www.kap.org.tr"
                "/tr/Bildirim/"
                f"{disclosure_index}"
            ),
            "html_length": len(html),
            "text_length": len(page_text),
            "text_preview": page_text[:4000],
            "embedded_data": embedded_data,
            "detail_fields": detail_fields,
            "normalized_fields": normalized_fields,
            "analysis": analysis,
            "commentary": commentary,
            "financial_matches": financial_matches,
            "income_statement_preview": (
                income_statement_preview
            ),
            "financial_data": financial_data,
            "financial_parse_error": financial_parse_error,
            "financial_structure": financial_structure,
            "normalized_financial_tables": normalized_financial_tables,
        }
    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        ) from error

    
    except httpx.TimeoutException as error:
        raise HTTPException(
            status_code=504,
            detail=(
                "KAP bildirim detay isteği "
                "zaman aşımına uğradı."
            )
        ) from error

    except httpx.HTTPStatusError as error:

        if error.response.status_code == 404:
            raise HTTPException(
                status_code=404,
                detail=(
                    "KAP bildirimi "
                    "bulunamadı."
                )
            ) from error

        raise HTTPException(
            status_code=502,
            detail=(
                "KAP detay sayfası hatalı "
                "cevap verdi: "
                f"{error.response.status_code}"
            )
        ) from error

    except httpx.RequestError as error:
        raise HTTPException(
            status_code=503,
            detail=(
                "KAP servisine "
                "bağlanılamadı."
            )
        ) from error

@app.post(
    "/kap/disclosures/{disclosure_index}/financials/sync",
    dependencies=[Depends(require_admin)],
)
async def sync_financial_report(
    disclosure_index: int
):
    try:
        return await financial_report_sync_service.sync(
            disclosure_index=disclosure_index
        )

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        ) from error

    except httpx.TimeoutException as error:
        raise HTTPException(
            status_code=504,
            detail="Finansal rapor isteği zaman aşımına uğradı."
        ) from error

    except httpx.HTTPStatusError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "KAP finansal rapor isteği başarısız: "
                f"{error.response.status_code}"
            )
        ) from error

    except httpx.RequestError as error:
        raise HTTPException(
            status_code=503,
            detail="KAP servisine bağlanılamadı."
        ) from error


@app.get(
    "/kap/disclosures/{disclosure_index}/financials"
)
async def get_saved_financial_report(
    disclosure_index: int,
):
    try:
        result = await financial_report_service.get_saved_report(
            disclosure_index=disclosure_index,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error),
        ) from error

    if result is None:
        raise HTTPException(
            status_code=404,
            detail="Bildirim bulunamadı.",
        )

    return result
@app.post("/exchange-rates/convert")
async def convert_currency(
    request: CurrencyConversionRequest
):
    try:
        result = await exchange_rate_service.convert_to_try(
            amount=request.amount,
            currency=request.currency,
            published_at=request.published_at
        )

        formatted = money_format_service.format_amount(
            value=result["amount_try"],
            currency="TRY"
        )

        result["amount_try_display"] = formatted["display"]
        result["amount_try_short"] = formatted["short"]

        return result

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        ) from error

    except httpx.TimeoutException as error:
        raise HTTPException(
            status_code=504,
            detail="TCMB kur isteği zaman aşımına uğradı."
        ) from error

    except httpx.HTTPStatusError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "TCMB kur isteği başarısız: "
                f"{error.response.status_code}"
            )
        ) from error

    except httpx.RequestError as error:
        raise HTTPException(
            status_code=503,
            detail="TCMB servisine bağlanılamadı."
        ) from error


@app.get(
    "/kap/disclosures/{disclosure_index}/contract-comparison"
)
async def compare_disclosure_contract(
    disclosure_index: int,
    include_ai: bool = Query(default=False)
):
    try:
        if include_ai:
            return (
                await contract_comparison_service
                .compare_with_commentary(
                    disclosure_index=disclosure_index
                )
            )

        return await contract_comparison_service.compare(
            disclosure_index=disclosure_index
        )

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        ) from error

    except httpx.TimeoutException as error:
        raise HTTPException(
            status_code=504,
            detail="KAP veya TCMB isteği zaman aşımına uğradı."
        ) from error

    except httpx.HTTPStatusError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "KAP veya TCMB isteği başarısız: "
                f"{error.response.status_code}"
            )
        ) from error

    except httpx.RequestError as error:
        raise HTTPException(
            status_code=503,
            detail="KAP veya TCMB servisine bağlanılamadı."
        ) from error


@app.post(
    "/kap/disclosures/{disclosure_index}/content/sync",
    dependencies=[Depends(require_admin)],
)
async def sync_disclosure_content(
    disclosure_index: int
):
    try:
        return await disclosure_content_service.sync(
            disclosure_index=disclosure_index
        )

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        ) from error

    except httpx.TimeoutException as error:
        raise HTTPException(
            status_code=504,
            detail="KAP içerik isteği zaman aşımına uğradı."
        ) from error

    except httpx.HTTPStatusError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "KAP içerik isteği başarısız: "
                f"{error.response.status_code}"
            )
        ) from error

    except httpx.RequestError as error:
        raise HTTPException(
            status_code=503,
            detail="KAP servisine bağlanılamadı."
        ) from error


@app.get(
    "/kap/disclosures/{disclosure_index}/content"
)
async def get_saved_disclosure_content(
    disclosure_index: int
):
    async with SessionLocal() as session:
        disclosure = (
            await disclosure_repository.get_disclosure_by_index(
                session=session,
                disclosure_index=disclosure_index
            )
        )

        if disclosure is None:
            raise HTTPException(
                status_code=404,
                detail="Bildirim veritabanında bulunamadı."
            )

        content = (
            await disclosure_content_repository.get_content(
                session=session,
                disclosure_id=disclosure.id
            )
        )

        if content is None:
            raise HTTPException(
                status_code=404,
                detail=(
                    "Bildirimin detay metni henüz kaydedilmemiş. "
                    "Önce content/sync endpoint'ini çalıştır."
                )
            )

        return {
            "disclosure_index": disclosure_index,
            "disclosure_id": content.disclosure_id,
            "source_url": content.source_url,
            "parser_version": content.parser_version,
            "content_hash": content.content_hash,
            "text_length": len(content.clean_text),
            "clean_text": content.clean_text,
            "fetched_at": content.fetched_at,
            "created_at": content.created_at,
            "updated_at": content.updated_at
        }

@app.get(
    "/kap/disclosures/{disclosure_index}/chunks/preview",
    dependencies=[Depends(require_admin)],
)
async def preview_disclosure_chunks(
    disclosure_index: int,
    max_chars: int = Query(
        default=1200,
        ge=100,
        le=5000
    ),
    overlap_chars: int = Query(
        default=200,
        ge=0,
        le=2000
    )
):
    async with SessionLocal() as session:
        disclosure = (
            await disclosure_repository.get_disclosure_by_index(
                session=session,
                disclosure_index=disclosure_index
            )
        )

        if disclosure is None:
            raise HTTPException(
                status_code=404,
                detail="Bildirim veritabanında bulunamadı."
            )

        content = (
            await disclosure_content_repository.get_content(
                session=session,
                disclosure_id=disclosure.id
            )
        )

        if content is None:
            raise HTTPException(
                status_code=404,
                detail=(
                    "Bildirimin temiz metni henüz kaydedilmemiş. "
                    "Önce content/sync endpoint'ini çalıştır."
                )
            )

        clean_text = content.clean_text
        source_url = content.source_url
        content_hash = content.content_hash
        parser_version = content.parser_version

    try:
        chunks = text_chunk_service.split_text(
            text=clean_text,
            max_chars=max_chars,
            overlap_chars=overlap_chars
        )

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        ) from error

    return {
        "disclosure_index": disclosure_index,
        "source_url": source_url,
        "content_hash": content_hash,
        "parser_version": parser_version,
        "chunker_version": text_chunk_service.CHUNKER_VERSION,
        "text_length": len(clean_text),
        "max_chars": max_chars,
        "overlap_chars": overlap_chars,
        "chunk_count": len(chunks),
        "chunks": chunks
    }

@app.post(
    "/kap/disclosures/{disclosure_index}/chunks/sync",
    dependencies=[Depends(require_admin)],
)
async def sync_disclosure_chunks(
    disclosure_index: int,
    max_chars: int = Query(
        default=1200,
        ge=100,
        le=5000
    ),
    overlap_chars: int = Query(
        default=200,
        ge=0,
        le=2000
    )
):
    try:
        return await disclosure_chunk_service.sync(
            disclosure_index=disclosure_index,
            max_chars=max_chars,
            overlap_chars=overlap_chars
        )

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        ) from error


@app.get(
    "/kap/disclosures/{disclosure_index}/chunks"
)
async def get_saved_disclosure_chunks(
    disclosure_index: int
):
    try:
        return await disclosure_chunk_service.get_saved(
            disclosure_index=disclosure_index
        )

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        ) from error

@app.post("/ai/embeddings/test",
    dependencies=[Depends(require_admin)],
)
async def test_embedding(
    request: EmbeddingTestRequest
):
    try:
        if request.input_type == "document":
            vector = await embedding_service.embed_document(
                text=request.text,
                title=request.title
            )
        else:
            vector = await embedding_service.embed_query(
                question=request.text
            )

        norm = math.sqrt(
            sum(value * value for value in vector)
        )

        return {
            "model": embedding_service.MODEL,
            "input_type": request.input_type,
            "input_format_version": (
                embedding_service.INPUT_FORMAT_VERSION
            ),
            "text_length": len(request.text),
            "dimensions": len(vector),
            "vector_norm": round(norm, 6),
            "vector_preview": vector[:8]
        }

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        ) from error

    except httpx.TimeoutException as error:
        raise HTTPException(
            status_code=504,
            detail="Embedding isteği zaman aşımına uğradı."
        ) from error

    except httpx.HTTPStatusError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "Ollama embedding isteği başarısız: "
                f"{error.response.status_code}"
            )
        ) from error

    except httpx.RequestError as error:
        raise HTTPException(
            status_code=503,
            detail="Ollama servisine bağlanılamadı."
        ) from error

    except RuntimeError as error:
        raise HTTPException(
            status_code=502,
            detail=str(error)
        ) from error

@app.post(
    "/kap/disclosures/{disclosure_index}/embeddings/sync",
    dependencies=[Depends(require_admin)],
)
async def sync_disclosure_embeddings(
    disclosure_index: int
):
    try:
        return await disclosure_embedding_service.sync(
            disclosure_index=disclosure_index
        )

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        ) from error

    except httpx.TimeoutException as error:
        raise HTTPException(
            status_code=504,
            detail="Embedding isteği zaman aşımına uğradı."
        ) from error

    except httpx.HTTPStatusError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "Ollama isteği başarısız: "
                f"{error.response.status_code}"
            )
        ) from error

    except httpx.RequestError as error:
        raise HTTPException(
            status_code=503,
            detail="Ollama servisine bağlanılamadı."
        ) from error

    except RuntimeError as error:
        raise HTTPException(
            status_code=502,
            detail=str(error)
        ) from error

@app.get(
    "/kap/disclosures/{disclosure_index}/embeddings"
)
async def get_saved_disclosure_embeddings(
    disclosure_index: int
):
    try:
        return await disclosure_embedding_service.get_saved(
            disclosure_index=disclosure_index
        )

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        ) from error

    except httpx.TimeoutException as error:
        raise HTTPException(
            status_code=504,
            detail="Ollama model bilgisi isteği zaman aşımına uğradı."
        ) from error

    except httpx.HTTPStatusError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "Ollama model bilgisi isteği başarısız: "
                f"{error.response.status_code}"
            )
        ) from error

    except httpx.RequestError as error:
        raise HTTPException(
            status_code=503,
            detail="Ollama servisine bağlanılamadı."
        ) from error

    except RuntimeError as error:
        raise HTTPException(
            status_code=502,
            detail=str(error)
        ) from error

@app.post(
    "/kap/disclosures/{disclosure_index}/search",
    dependencies=[Depends(require_admin)],
)
async def search_disclosure_chunks(
    disclosure_index: int,
    request: DisclosureSearchRequest
):
    try:
        return await disclosure_search_service.search(
            disclosure_index=disclosure_index,
            question=request.question,
            top_k=request.top_k
        )

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        ) from error

    except httpx.TimeoutException as error:
        raise HTTPException(
            status_code=504,
            detail="Arama embedding isteği zaman aşımına uğradı."
        ) from error

    except httpx.HTTPStatusError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "Ollama arama isteği başarısız: "
                f"{error.response.status_code}"
            )
        ) from error

    except httpx.RequestError as error:
        raise HTTPException(
            status_code=503,
            detail="Ollama servisine bağlanılamadı."
        ) from error

    except RuntimeError as error:
        raise HTTPException(
            status_code=502,
            detail=str(error)
        ) from error

@app.post(
    "/ai/stocks/{symbol}/search",
    dependencies=[Depends(require_admin)],
)
async def search_stock_disclosures(
    symbol: str,
    request: DisclosureSearchRequest
):
    try:
        return await stock_search_service.search(
            symbol=symbol,
            question=request.question,
            top_k=request.top_k
        )

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        ) from error

    except httpx.TimeoutException as error:
        raise HTTPException(
            status_code=504,
            detail="Arama embedding isteği zaman aşımına uğradı."
        ) from error

    except httpx.HTTPStatusError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "Ollama arama isteği başarısız: "
                f"{error.response.status_code}"
            )
        ) from error

    except httpx.RequestError as error:
        raise HTTPException(
            status_code=503,
            detail="Ollama servisine bağlanılamadı."
        ) from error

    except RuntimeError as error:
        raise HTTPException(
            status_code=502,
            detail=str(error)
        ) from error

@app.post(
    "/ai/stocks/{symbol}/rag/ask",
    dependencies=[Depends(require_admin)],
)
async def ask_stock_with_rag(
    symbol: str,
    request: DisclosureSearchRequest
):
    try:
        # Keep the old URL, but do not bypass planning or calculation guards.
        return await stock_question_service.answer_question(
            symbol=symbol,
            question=request.question,
            top_k=request.top_k
        )

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        ) from error

    except httpx.TimeoutException as error:
        raise HTTPException(
            status_code=504,
            detail="Ollama isteği zaman aşımına uğradı."
        ) from error

    except httpx.HTTPStatusError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "Ollama isteği başarısız: "
                f"{error.response.status_code}"
            )
        ) from error

    except httpx.RequestError as error:
        raise HTTPException(
            status_code=503,
            detail="Ollama servisine bağlanılamadı."
        ) from error

    except RuntimeError as error:
        raise HTTPException(
            status_code=502,
            detail=str(error)
        ) from error

@app.post(
    "/kap/disclosures/{disclosure_index}/index/sync",
    dependencies=[Depends(require_admin)],
)
async def sync_disclosure_index(
    disclosure_index: int,
    max_chars: int = Query(
        default=1200,
        ge=100,
        le=5000
    ),
    overlap_chars: int = Query(
        default=200,
        ge=0,
        le=2000
    )
):
    try:
        return await disclosure_index_service.sync(
            disclosure_index=disclosure_index,
            max_chars=max_chars,
            overlap_chars=overlap_chars
        )

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        ) from error

    except httpx.TimeoutException as error:
        raise HTTPException(
            status_code=504,
            detail="KAP veya Ollama isteği zaman aşımına uğradı."
        ) from error

    except httpx.HTTPStatusError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "KAP veya Ollama isteği başarısız: "
                f"{error.response.status_code}"
            )
        ) from error

    except httpx.RequestError as error:
        raise HTTPException(
            status_code=503,
            detail="KAP veya Ollama servisine bağlanılamadı."
        ) from error

    except RuntimeError as error:
        raise HTTPException(
            status_code=502,
            detail=str(error)
        ) from error

@app.post(
    "/ai/stocks/{symbol}/index/sync",
    dependencies=[Depends(require_admin)],
)
async def sync_stock_rag_index(
    symbol: str,
    limit: int = Query(
        default=3,
        ge=1,
        le=5
    )
):
    try:
        return await stock_index_service.sync(
            symbol=symbol,
            limit=limit
        )

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        ) from error

@app.post(
    "/ai/stocks/{symbol}/plan",
    dependencies=[Depends(require_admin)],
)
async def plan_stock_question(
    symbol: str,
    request: DisclosureSearchRequest
):
    try:
        return await question_planner_service.plan(
            symbol=symbol,
            question=request.question
        )

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        ) from error

    except httpx.TimeoutException as error:
        raise HTTPException(
            status_code=504,
            detail="Soru planlama isteği zaman aşımına uğradı."
        ) from error

    except httpx.HTTPStatusError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "Ollama isteği başarısız: "
                f"{error.response.status_code}"
            )
        ) from error

    except httpx.RequestError as error:
        raise HTTPException(
            status_code=503,
            detail="Ollama servisine bağlanılamadı."
        ) from error

    except RuntimeError as error:
        raise HTTPException(
            status_code=502,
            detail=str(error)
        ) from error

@app.post(
    "/ai/stocks/{symbol}/query",
    dependencies=[Depends(require_admin)],
)
async def query_stock(
    symbol: str,
    request: DisclosureSearchRequest
):
    try:
        return await stock_question_service.answer_question(
            symbol=symbol,
            question=request.question,
            top_k=request.top_k
        )

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        ) from error

    except httpx.TimeoutException as error:
        raise HTTPException(
            status_code=504,
            detail="Ollama isteği zaman aşımına uğradı."
        ) from error

    except httpx.HTTPStatusError as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "Ollama isteği başarısız: "
                f"{error.response.status_code}"
            )
        ) from error

    except httpx.RequestError as error:
        raise HTTPException(
            status_code=503,
            detail="Ollama servisine bağlanılamadı."
        ) from error

    except RuntimeError as error:
        raise HTTPException(
            status_code=502,
            detail=str(error)
        ) from error

@app.get(
    "/kap/disclosures/{disclosure_index}/financials/comparison"
)
async def compare_financial_report(
    disclosure_index: int,
    period_start: date = Query(...),
    period_end: date = Query(...),
    statement_scope: str = Query(
        default="Konsolide",
        min_length=1,
        max_length=50,
    ),
    include_ai: bool = Query(default=False),
):
    try:
        result = (
            await financial_comparison_service.compare_year_over_year(
                disclosure_index=disclosure_index,
                period_start=period_start,
                period_end=period_end,
                statement_scope=statement_scope,
            )
        )
    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error),
        ) from error

    if include_ai:
        return await financial_summary_service.add_ai_analysis(
            comparison=result,
        )

    result["ai_status"] = "not_requested"
    result["llm_generation_used"] = False

    return result
