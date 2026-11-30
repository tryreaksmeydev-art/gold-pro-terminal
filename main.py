from app import app
from app.analytics import router as analytics_router

app.include_router(analytics_router)

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)