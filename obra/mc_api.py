from fastapi import APIRouter

from . import multicamera as mc
from .mc_models import ConfigUpdate, Decision, ManualPair, Truth


def router(config):
    api=APIRouter(prefix="/api/multicamera",tags=["Multicámara"])

    @api.get("")
    def state():return mc.state(config())

    @api.put("/config")
    def save(value:ConfigUpdate):
        c=config();mc.save_configuration(c,value.config.model_dump(),value.expected_revision)
        return mc.state(c)

    @api.post("/generate")
    def generate():return mc.generate(config())

    @api.put("/proposals/{link_id}")
    def decision(link_id:str,value:Decision):return mc.review_proposal(config(),link_id,value.model_dump())

    @api.post("/manual")
    def manual(value:ManualPair):return mc.manual_proposal(config(),value.model_dump())

    @api.put("/truth/{node_id}")
    def truth(node_id:str,value:Truth):return mc.save_truth(config(),node_id,value.model_dump())

    return api
