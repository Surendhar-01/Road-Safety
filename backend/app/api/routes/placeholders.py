from fastapi import APIRouter

investigations_router = APIRouter(prefix="/investigations", tags=["investigations"])
recommendations_router = APIRouter(prefix="/recommendations", tags=["recommendations"])



@investigations_router.get("")
async def investigations_placeholder():
    return {"status": "not_implemented", "module": "investigations"}


@recommendations_router.get("")
async def recommendations_placeholder():
    return {"status": "not_implemented", "module": "recommendations"}
