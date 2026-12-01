"""Mount bath compartment measurement and physical verification."""
from fastapi import APIRouter
from domain import asset_routes,decode_routes,model_routes,release_routes,sweep_routes
router=APIRouter()
for section in (asset_routes,sweep_routes,decode_routes,model_routes,release_routes):
    router.include_router(section.router)
