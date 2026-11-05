"""Small, explainable appearance descriptor. Not a trained re-identification model."""
import math


def describe(image, box):
    x1,y1,x2,y2=box
    crop=image.crop((int(x1*image.width),int(y1*image.height),max(int(x2*image.width),int(x1*image.width)+1),max(int(y2*image.height),int(y1*image.height)+1))).convert("RGB")
    hist=crop.resize((32,32)).histogram()
    color=[sum(hist[ch*256+k:ch*256+k+32])/1024 for ch in range(3) for k in range(0,256,32)]
    pixels=list(crop.resize((8,8)).getdata())
    vector=[v/255 for p in pixels for v in p]
    # Remove each channel's mean: a uniformly colored crop is not spatial evidence.
    means=[sum(p[ch]/255 for p in pixels)/len(pixels) for ch in range(3)]
    centered=[v-means[i%3] for i,v in enumerate(vector)]
    norm=math.sqrt(sum(v*v for v in centered))
    return {"method":"rgb-grid-v1","color":color,"pattern":[v/norm for v in centered] if norm else [0.0]*len(centered),
            "contrast":norm/math.sqrt(len(centered))}


def similarity(a,b):
    if not a or not b or a.get("method")!="rgb-grid-v1" or b.get("method")!="rgb-grid-v1":return None
    if min(a.get("contrast",0),b.get("contrast",0))<.025:return None
    if len(a.get("pattern",[]))!=192 or len(b.get("pattern",[]))!=192 or len(a.get("color",[]))!=24 or len(b.get("color",[]))!=24:return None
    color=max(0.0,1-sum(abs(x-y) for x,y in zip(a["color"],b["color"]))/6)
    dot=sum(x*y for x,y in zip(a["pattern"],b["pattern"]))
    pattern=max(0.0,min(1.0,(dot+1)/2))
    return {"color":color,"pattern":pattern,"combined":.4*color+.6*pattern,"method":"rgb-grid-v1"}
