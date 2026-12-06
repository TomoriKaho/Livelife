"""Central registry for the small set of currently implemented API routers.

New business routers are added here only after their HTTP contract is agreed.
"""

from fastapi import APIRouter

from app.api.accounts.router import router as auth_router
from app.api.agent.router import router as agent_router
from app.api.content_feed.router import router as content_router
from app.api.demo.router import router as demo_router
from app.api.favorites.articles import router as article_favorites_router
from app.api.favorites.router import router as favorites_router
from app.api.feedback.router import router as feedback_router
from app.api.health.router import router as health_router
from app.api.locations.router import router as locations_router
from app.api.notifications.router import router as notifications_router
from app.api.preferences.router import router as preferences_router
from app.api.profile.router import router as profile_router
from app.api.recommendations.router import router as recommendations_router

router = APIRouter()
router.include_router(preferences_router)
router.include_router(recommendations_router)
router.include_router(notifications_router)
router.include_router(content_router)
router.include_router(auth_router)
router.include_router(favorites_router)
router.include_router(article_favorites_router)
router.include_router(feedback_router)
router.include_router(health_router)
router.include_router(agent_router)
router.include_router(profile_router)
router.include_router(locations_router)
router.include_router(demo_router, prefix="/test", tags=["demo"])
