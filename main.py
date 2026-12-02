from app import app
from app.analytics import router as analytics_router, attach_analytics_middleware
from app.reaksmey_desk import router as reaksmey_router
# from app.mobile_brain_api import router as mobile_brain_router
from app.mobile_brain_api import router as mobile_brain_router
app.include_router(mobile_brain_router)

attach_analytics_middleware(app)
app.include_router(analytics_router)
app.include_router(reaksmey_router)
# app.include_router(mobile_brain_router)

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)