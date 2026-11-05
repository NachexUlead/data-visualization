"""Auditable cross-camera hypotheses. A class or a timestamp never establishes identity."""
from collections import defaultdict
from datetime import datetime, timedelta
from threading import RLock

from .analysis import active_run, fingerprint, inventory, sample_context
from .appearance import similarity
from .mc_models import MCConfig
from .storage import now, read_json, source_identity, source_key, write_json

LOCK=RLock()
MATCH_PARAMETERS={"version":1,"color_min":.75,"pattern_min":.87,"combined_min":.85,"mutual_margin":.06,"descriptor":"rgb-grid-v1"}


def configuration(c):
    raw=read_json(c["out"]/"multicamera-config.json",{"schema_version":1,"source_root":source_identity(c),"works":[],"cameras":[],"assignments":[],"relations":[]})
    model=MCConfig.model_validate(raw)
    if model.source_root!=source_identity(c):raise ValueError("La configuración multicámara pertenece a otra fuente.")
    value=model.model_dump()
    return value,fingerprint(value)


def save_configuration(c,value,expected_revision):
    with LOCK:
        _,revision=configuration(c)
        if expected_revision!=revision:raise ValueError("La configuración cambió. Recarga antes de guardar.")
        model=MCConfig.model_validate(value)
        if model.source_root!=source_identity(c):raise ValueError("Fuente incorrecta en la configuración.")
        entries={e["id"]:e for e in inventory(c)["entries"]}
        for a in model.assignments:
            if a.image_id not in entries or a.source_key!=source_key(entries[a.image_id]):raise ValueError("Una asignación usa una fotografía ausente o desactualizada.")
        write_json(c["out"]/"multicamera-config.json",model.model_dump())


def observations(c,config):
    try:
        sample,review=sample_context(c)
        run=active_run(c,sample)
    except ValueError:
        return [],None,["La muestra falta o está desactualizada."]
    if not run:return [],None,["No hay detecciones vigentes en la muestra. No se crean observaciones ficticias."]
    cameras={v["id"]:v for v in config["cameras"]}; works={v["id"]:v for v in config["works"]}
    assignments={v["image_id"]:v for v in config["assignments"]}
    nodes=[]
    for e in sample["entries"]:
        assignment=assignments.get(e["id"],{})
        cam=cameras.get(assignment.get("camera_id"),{})
        work=works.get(cam.get("work_id"),{})
        valid_assignment=assignment.get("source_key")==source_key(e)
        timestamp=(assignment.get("capture_override") if valid_assignment else None) or e["captured_at"]
        corrected=(datetime.fromisoformat(timestamp)+timedelta(seconds=cam.get("clock_offset_seconds",0))).isoformat() if timestamp else None
        reasons=[]
        if not valid_assignment or not assignment.get("verified"):reasons.append("Asignación de fotografía a cámara sin verificar")
        if not cam.get("verified"):reasons.append("Identidad de cámara sin verificar")
        if not work.get("verified"):reasons.append("Obra sin verificar")
        if not cam.get("clock_verified") or not timestamp:reasons.append("Base temporal sin verificar")
        for box in run["images"].get(e["id"],{}).get("boxes",[]):
            node_id="D-"+fingerprint([run["signature"],e["id"],source_key(e),box["id"],box["box"],box["class"]])
            x=(box["box"][0]+box["box"][2])/2; y=(box["box"][1]+box["box"][3])/2
            zones=[z["id"] for z in cam.get("zones",[]) if z["rect"][0]<=x<=z["rect"][2] and z["rect"][1]<=y<=z["rect"][3]]
            node={"id":node_id,"image_id":e["id"],"path":e["path"],"source_key":source_key(e),
                  "source_sha256":run["images"][e["id"]].get("source_sha256"),"detection_id":box["id"],
                  "local_id":e["id"]+":"+box["id"],"local_id_kind":"detection_per_image",
                  "class":box["class"],"box":box["box"],"score":box["score"],"appearance_v2":box.get("appearance_v2"),
                  "camera_id":cam.get("id"),"camera_name":cam.get("name","Cámara sin asignar"),"work_id":work.get("id"),
                  "work_name":work.get("name"),"captured_at":e["captured_at"],"corrected_at":corrected,
                  "time_uncertainty_seconds":cam.get("time_uncertainty_seconds",0),"zone_id":zones[0] if len(zones)==1 else None,
                  "eligible":not reasons and len(zones)==1,"ineligible_reasons":reasons+([] if len(zones)==1 else ["Zona no identificada o ambigua"])}
            nodes.append(node)
    nodes.sort(key=lambda n:(n["corrected_at"] or "~",n["image_id"],-n["score"],n["id"]))
    return nodes,run,[]


def base_state(c):
    config,revision=configuration(c)
    nodes,run,notices=observations(c,config)
    context=fingerprint({"source":source_identity(c),"config":revision,"parameters":MATCH_PARAMETERS,"run":run.get("signature") if run else None,
                         "sample":run.get("sample_id") if run else None,"nodes":[n["id"] for n in nodes]})
    if len([v for v in config["cameras"] if v["verified"]])<2:
        notices.append("Se requieren al menos dos cámaras identificadas y verificadas para probar correspondencias multicámara.")
    return config,revision,nodes,run,notices,context


def pair_evidence(a,b,relation,require_appearance=True):
    if not a["eligible"] or not b["eligible"]:return None
    if a["camera_id"]==b["camera_id"] or a["work_id"]!=b["work_id"] or a["class"]!=b["class"]:return None
    if a.get("source_sha256") and a["source_sha256"]==b.get("source_sha256"):return None
    if not relation["verified"] or a["zone_id"]!=relation["from_zone"] or b["zone_id"]!=relation["to_zone"]:return None
    signed=(datetime.fromisoformat(b["corrected_at"])-datetime.fromisoformat(a["corrected_at"])).total_seconds()
    delta=abs(signed) if relation["kind"]=="overlap" else signed
    uncertainty=a["time_uncertainty_seconds"]+b["time_uncertainty_seconds"]
    # The entire uncertainty interval must fit the verified transition window.
    lower=max(0,delta-uncertainty) if relation["kind"]=="overlap" else delta-uncertainty
    if lower<relation["min_seconds"] or delta+uncertainty>relation["max_seconds"]:return None
    appearance=similarity(a.get("appearance_v2"),b.get("appearance_v2"))
    if require_appearance and (not appearance or appearance["color"]<MATCH_PARAMETERS["color_min"] or appearance["pattern"]<MATCH_PARAMETERS["pattern_min"] or appearance["combined"]<MATCH_PARAMETERS["combined_min"]):return None
    return {"class_match":True,"appearance":appearance,"delta_seconds":signed,"window_delta_seconds":delta,
            "uncertainty_seconds":uncertainty,"relation_id":relation["id"],"relation_kind":relation["kind"],
            "from_zone":a["zone_id"],"to_zone":b["zone_id"],"min_seconds":relation["min_seconds"],"max_seconds":relation["max_seconds"],
            "zone_evidence":relation["evidence"],"limits":"Color y patrón espacial no son una prueba de identidad ni una probabilidad calibrada. Revisa ambas imágenes."}


def make_proposal(a,b,evidence,context,origin="automatic"):
    return {"id":"L-"+fingerprint([context,a["id"],b["id"],evidence["relation_id"],origin]),"a":a["id"],"b":b["id"],
            "origin":origin,"score":evidence["appearance"]["combined"] if evidence.get("appearance") else None,
            "evidence":evidence,"auto_group":False}


def current_generation(c,context):
    generation=read_json(c["out"]/"multicamera-proposals.json",{})
    return generation if generation.get("context")==context else None


def generate(c):
    with LOCK:
        config,revision,nodes,run,notices,context=base_state(c)
        if len(nodes)>1000:raise ValueError("Reduce la muestra a menos de 1000 detecciones para este ensayo.")
        by_cam=defaultdict(list)
        for n in nodes:by_cam[n["camera_id"]].append(n)
        proposals=[]
        for relation in config["relations"]:
            for a in by_cam[relation["from_camera"]]:
                for b in by_cam[relation["to_camera"]]:
                    evidence=pair_evidence(a,b,relation)
                    if evidence:proposals.append(make_proposal(a,b,evidence,context))
        if len(proposals)>5000:raise ValueError("Demasiados candidatos; reduce la muestra o la ventana temporal.")
        # Only unambiguous mutual best candidates in each image pair join a provisional component.
        left,right=defaultdict(list),defaultdict(list); lookup={n["id"]:n for n in nodes}
        for p in proposals:
            left[(p["a"],lookup[p["b"]]["image_id"])].append(p)
            right[(p["b"],lookup[p["a"]]["image_id"])].append(p)
        def unambiguous(group,p):
            ordered=sorted(group,key=lambda q:(-q["score"],q["id"]))
            return ordered[0]["id"]==p["id"] and (len(ordered)==1 or ordered[0]["score"]-ordered[1]["score"]>=MATCH_PARAMETERS["mutual_margin"])
        for p in proposals:
            p["auto_group"]=unambiguous(left[(p["a"],lookup[p["b"]]["image_id"])],p) and unambiguous(right[(p["b"],lookup[p["a"]]["image_id"])],p)
            p["ambiguity_note"]="Mejor candidato mutuo con margen suficiente." if p["auto_group"] else "Hay candidatos visualmente similares; no se agrupan automáticamente."
        previous=current_generation(c,context)
        manual=[p for p in (previous or {}).get("proposals",[]) if p["origin"]=="manual"]
        value={"context":context,"generated_at":now(),"run_signature":run.get("signature") if run else None,
               "sample_id":run.get("sample_id") if run else None,"config_revision":revision,
               "proposals":proposals+manual,"notices":notices,
               "parameters":MATCH_PARAMETERS}
        write_json(c["out"]/"multicamera-proposals.json",value)
        return state(c)


def decisions(c,context):
    value=read_json(c["out"]/"multicamera-decisions.json",{})
    return {k:v for k,v in value.get("decisions",{}).items() if v.get("context")==context}


def partitions(nodes,proposals,votes,include_pending):
    by_id={n["id"]:n for n in nodes}; parents={n:n for n in by_id}; groups={n:{n} for n in by_id}
    def root(n):
        while parents[n]!=n:
            parents[n]=parents[parents[n]];n=parents[n]
        return n
    rejected=[(p["a"],p["b"]) for p in proposals if votes.get(p["id"],{}).get("status")=="rejected"]
    conflicts=[]
    confirmed=[p for p in proposals if votes.get(p["id"],{}).get("status")=="confirmed"]
    pending=[p for p in proposals if p["auto_group"] and p["id"] not in votes] if include_pending else []
    for p in sorted(confirmed,key=lambda p:p["id"])+sorted(pending,key=lambda p:(-(p["score"] or 0),p["id"])):
        a,b=root(p["a"]),root(p["b"])
        if a==b:continue
        members=groups[a]|groups[b]; images=[by_id[n]["image_id"] for n in members]
        frames=[by_id[n].get("source_sha256") or by_id[n]["image_id"] for n in members]
        reason=None
        if len(images)!=len(set(images)):reason="Dos detecciones de la misma fotografía no pueden compartir identidad."
        if len(frames)!=len(set(frames)):reason="Dos detecciones de la misma captura, incluidas copias exactas, no se unen por un camino transitivo."
        if len({by_id[n]["class"] for n in members})>1 or len({by_id[n]["work_id"] for n in members})>1:reason="Clase u obra incompatibles."
        if any(x in members and y in members for x,y in rejected):reason="Existe una correspondencia rechazada que impide esta unión, incluso por transitividad."
        if reason:
            conflicts.append({"link_id":p["id"],"reason":reason,"confirmed":p in confirmed});continue
        anchor,other=sorted((a,b));parents[other]=anchor;groups[anchor]=members;del groups[other]
    return {n:root(n) for n in by_id},conflicts


def review_proposal(c,link_id,decision):
    with LOCK:
        _,_,nodes,_,_,context=base_state(c)
        if decision["context"]!=context:raise ValueError("Cambió la configuración, muestra o detector. Recarga la evidencia.")
        generation=current_generation(c,context)
        proposals=(generation or {}).get("proposals",[])
        if not any(p["id"]==link_id for p in proposals):raise ValueError("Propuesta inexistente o desactualizada.")
        votes=decisions(c,context);votes[link_id]=decision
        _,conflicts=partitions(nodes,proposals,votes,False)
        if any(v["confirmed"] for v in conflicts):raise ValueError("Decisión incompatible con vínculos confirmados. Revisa el vínculo "+conflicts[0]["link_id"]+": "+conflicts[0]["reason"]+" Cambia primero las decisiones en conflicto.")
        stored=read_json(c["out"]/"multicamera-decisions.json",{"decisions":{},"history":[]})
        value={**decision,"link_id":link_id,"reviewed_at":now()}
        stored["decisions"][link_id]=value;stored["history"].append(value)
        write_json(c["out"]/"multicamera-decisions.json",stored)
        return state(c)


def manual_proposal(c,payload):
    with LOCK:
        config,_,nodes,_,_,context=base_state(c)
        if payload["context"]!=context:raise ValueError("La evidencia cambió; recarga.")
        lookup={n["id"]:n for n in nodes}
        if payload["a"] not in lookup or payload["b"] not in lookup:raise ValueError("Detección desconocida.")
        a,b=lookup[payload["a"]],lookup[payload["b"]]
        for relation in config["relations"]:
            if relation["from_camera"]==a["camera_id"] and relation["to_camera"]==b["camera_id"]:
                evidence=pair_evidence(a,b,relation,require_appearance=False)
                if evidence:break
        else:evidence=None
        if not evidence:raise ValueError("La propuesta manual también necesita cámaras, obra, zonas y tiempos compatibles y verificados.")
        evidence["manual_reason"]=payload["notes"]
        proposal=make_proposal(a,b,evidence,context,"manual")
        proposal["ambiguity_note"]="Propuesta manual; no agrupa identidades hasta confirmación humana."
        value=current_generation(c,context) or {"context":context,"generated_at":now(),"proposals":[]}
        if not any(p["id"]==proposal["id"] for p in value["proposals"]):value["proposals"].append(proposal)
        write_json(c["out"]/"multicamera-proposals.json",value)
        review_proposal(c,proposal["id"],{**{k:payload[k] for k in ("reviewer","notes","context")},"status":"uncertain"})
        return state(c)


def save_truth(c,node_id,payload):
    with LOCK:
        _,_,nodes,_,_,context=base_state(c)
        if payload["context"]!=context:raise ValueError("La evidencia cambió; recarga.")
        if node_id not in {n["id"] for n in nodes}:raise ValueError("Detección inexistente.")
        if payload.get("label") and not payload.get("independently_verified"):raise ValueError("La identidad de referencia requiere una verificación independiente de la propuesta.")
        stored=read_json(c["out"]/"multicamera-truth.json",{"labels":{},"history":[]})
        value={**payload,"node_id":node_id,"reviewed_at":now()}
        stored["labels"][node_id]=value;stored["history"].append(value)
        write_json(c["out"]/"multicamera-truth.json",stored)
        return state(c)


def evaluate(nodes,proposals,votes,labels,provisional,confirmed):
    lookup={n["id"]:n for n in nodes}
    valid={k:v for k,v in labels.items() if k in lookup and v.get("label") and v.get("independently_verified") and lookup[k]["eligible"]}
    auto=[p for p in proposals if p["origin"]=="automatic" and p["a"] in valid and p["b"] in valid]
    correct=sum(valid[p["a"]]["label"]==valid[p["b"]]["label"] for p in auto)
    false=len(auto)-correct
    truth_groups=defaultdict(list)
    for n,v in valid.items():truth_groups[(lookup[n]["work_id"],v["label"])].append(n)
    truth_groups={k:v for k,v in truth_groups.items() if len({lookup[n]["camera_id"] for n in v})>=2}
    true_pairs={frozenset((a,b)) for group in truth_groups.values() for i,a in enumerate(group) for b in group[i+1:] if lookup[a]["camera_id"]!=lookup[b]["camera_id"]}
    proposed_pairs={frozenset((p["a"],p["b"])) for p in auto}
    def fragmented(partition):return sum(max(0,len({partition[n] for n in group})-1) for group in truth_groups.values()) if truth_groups else None
    def fragmented_identities(partition):return sum(len({partition[n] for n in group})>1 for group in truth_groups.values()) if truth_groups else None
    def false_merges(partition):
        groups=defaultdict(set)
        for n,v in valid.items():groups[partition[n]].add((lookup[n]["work_id"],v["label"]))
        return sum(len(v)>1 for v in groups.values()) if valid else None
    return {"verified_nodes":len(valid),"cross_camera_truth_objects":len(truth_groups),"reviewed_auto_links":len(auto),
            "correct_links":correct if auto else None,"false_links":false if auto else None,
            "precision":correct/len(auto) if auto else None,"known_missed_links":len(true_pairs-proposed_pairs) if true_pairs else None,
            "provisional_fragments":fragmented(provisional),"confirmed_fragments":fragmented(confirmed),
            "provisional_fragmented_identities":fragmented_identities(provisional),"confirmed_fragmented_identities":fragmented_identities(confirmed),
            "false_merged_groups":false_merges(provisional),"scope":"Solo etiquetas independientes de las detecciones actuales; sin extrapolar al conjunto.",
            "human_decisions":{status:sum(v.get("status")==status for v in votes.values()) for status in ("confirmed","rejected","uncertain")}}


def state(c):
    with LOCK:
        config,revision,nodes,run,notices,context=base_state(c)
        generation=current_generation(c,context);proposals=(generation or {}).get("proposals",[])
        votes=decisions(c,context)
        provisional,conflicts=partitions(nodes,proposals,votes,True)
        confirmed,_=partitions(nodes,proposals,votes,False)
        labels=read_json(c["out"]/"multicamera-truth.json",{}).get("labels",{})
        evaluation=evaluate(nodes,proposals,votes,labels,provisional,confirmed)
        public_nodes=[];objects=defaultdict(list)
        for n in nodes:
            value={k:v for k,v in n.items() if k!="appearance_v2"}
            value.update(global_id="OBJ-"+provisional[n["id"]][2:14],confirmed_global_id="OBJ-"+confirmed[n["id"]][2:14],truth=labels.get(n["id"]))
            public_nodes.append(value);objects[value["global_id"]].append(value)
        lookup={n["id"]:n for n in public_nodes}
        public_links=[{**p,"decision":votes.get(p["id"]),"status":votes.get(p["id"],{}).get("status","suggested"),
                       "proposed_global_id":lookup[p["a"]]["global_id"] if provisional[p["a"]]==provisional[p["b"]] else "PROP-"+p["id"][2:14]} for p in proposals]
        histories=[{"id":gid,"observations":items,"status":"confirmed" if len(items)>1 and len({n["confirmed_global_id"] for n in items})==1 else "suggested" if len(items)>1 else "unlinked",
                    "links":[p for p in public_links if p["a"] in {n["id"] for n in items} or p["b"] in {n["id"] for n in items}]} for gid,items in objects.items()]
        audit=read_json(c["out"]/"multicamera-view-audit.json")
        if audit:
            entries={e["id"]:e for e in inventory(c)["entries"]}
            audit={**audit,"stale":audit.get("source_root")!=source_identity(c) or any(k not in entries or source_key(entries[k])!=v for k,v in audit.get("image_keys",{}).items())}
        return {"config":config,"config_revision":revision,"context":context,"nodes":public_nodes,"proposals":public_links,
                "objects":histories,"evaluation":evaluation,"notices":notices,"conflicts":conflicts,"audit":audit,
                "generation_stale":bool(read_json(c["out"]/"multicamera-proposals.json")) and generation is None,
                "generation":{k:v for k,v in generation.items() if k!="proposals"} if generation else None}
