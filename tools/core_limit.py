"""Call once inside each NPU worker before model initialization / graph capture."""
import json
import os

def configure(mode, device=None, *, backend=None):
    if mode not in ('full','limited'):
        raise ValueError('full or limited')
    if backend is None:
        import torch, torch_npu
        backend = torch.npu
    if device is None:
        device = backend.current_device()
    if device != backend.current_device():
        raise RuntimeError('select local device before configure')
    if mode == 'limited':
        backend.set_device_limit(device, cube_num=4, vector_num=8)
    result = backend.get_device_limit(device)
    receipt = dict(pid=os.getpid(), rank=os.getenv('RANK'), device=device,
                   mode=mode, expected=[4,8] if mode=='limited' else [24,48],
                   readback=result, kernel_verified=False)
    print('ENGRAM_CORES '+json.dumps(receipt,default=str),flush=True)
    return receipt

if __name__ == '__main__':
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument('mode', choices=['full','limited'])
    p.add_argument('--device',type=int,default=0)
    args=p.parse_args()
    import torch,torch_npu
    torch.npu.set_device(args.device)
    configure(args.mode,args.device)
