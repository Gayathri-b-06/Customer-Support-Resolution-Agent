"""Local mock-service application factory."""

from fastapi import FastAPI


def create_app() -> FastAPI:
    app = FastAPI(title="Customer Support Mock Services")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
