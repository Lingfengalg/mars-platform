"""Check SAM2 image weight coverage and direct-vs-cached decoding on one real frame."""
import argparse
from pathlib import Path
from infer_prompt import Sam2Model, Sam2Processor, torch, np, sha, HASHES, infer_one


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model",type=Path,required=True)
    ap.add_argument("--sample",type=Path,required=True)
    ap.add_argument("--pred",type=Path,required=True)
    a=ap.parse_args()
    if not torch.cuda.is_available() or "4090" not in torch.cuda.get_device_name():
        raise RuntimeError("authorized GPU required")
    if any(sha(a.model/key)!=value for key,value in HASHES.items()):
        raise RuntimeError("model drift")
    processor=Sam2Processor.from_pretrained(str(a.model),local_files_only=True,trust_remote_code=False)
    model,info=Sam2Model.from_pretrained(str(a.model),local_files_only=True,trust_remote_code=False,
                                         use_safetensors=True,output_loading_info=True)
    print({k:len(v) for k,v in info.items()})
    print("unused_groups",sorted(set(key.split(".")[0] for key in info["unexpected_keys"])))
    if any(info.get(key) for key in ("missing_keys","mismatched_keys","error_msgs")):
        raise ValueError("image weights not fully loaded")
    model.to("cuda").eval()
    with np.load(a.sample,allow_pickle=False) as f:
        img=f["rgb"][0]
        frozen=f["masks"][f["views"]==0]
    with np.load(a.pred,allow_pickle=False) as f:
        ref=f["refined"][:len(frozen)]
        grid=f["grid"][f["views"]==0]
    h,w=img.shape[:2]
    with torch.inference_mode():
        refined,extra=infer_one(img,frozen,model,processor)
        if not np.array_equal(refined,ref) or not np.array_equal(grid,[mask for score,mask in extra]):
            raise ValueError("cached inference did not reproduce")
        boxes=[]
        for mask in frozen:
            y,x=np.where(np.unpackbits(mask,count=h*w).reshape(h,w))
            boxes.append([int(x.min()),int(y.min()),int(x.max()+1),int(y.max()+1)])
        inputs=processor(images=img,input_boxes=[boxes],return_tensors="pt").to("cuda")
        output=model(**inputs,multimask_output=False)
        masks=processor.post_process_masks(output.pred_masks,inputs["original_sizes"])[0]
        direct=np.packbits(masks[:,0].cpu().numpy().reshape(len(boxes),-1),axis=1)
        diff=np.unpackbits(direct^ref).sum()
        print("n_box",len(boxes),"n_grid",len(extra),"direct_differing_pixels",int(diff))
        if diff:
            raise ValueError("cached and direct box masks differ")


if __name__=="__main__":
    main()
