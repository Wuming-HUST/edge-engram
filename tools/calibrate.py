"""Single-process INT8 proxy. Run full and limited in separate processes."""
import argparse,json,statistics,time
from core_limit import configure

def main():
    p=argparse.ArgumentParser()
    p.add_argument('mode',choices=['full','limited'])
    p.add_argument('--device',type=int,default=0)
    p.add_argument('--mnk',type=int,nargs=3,default=[2048,4096,2048])
    p.add_argument('--iters',type=int,default=40)
    p.add_argument('--goal',type=float,help='comparison only, sustained TOPS')
    args=p.parse_args()
    m,n,k=args.mnk
    if min(m,n,k,args.iters)<=0 or args.goal is not None and args.goal<=0:p.error('positive values required')
    import torch,torch_npu
    torch.npu.set_device(args.device)
    receipt=configure(args.mode,args.device)
    torch.manual_seed(17)
    a=torch.randint(-2,3,(m,k),dtype=torch.int8,device='npu')
    b=torch.randint(-2,3,(k,n),dtype=torch.int8,device='npu')
    scale=torch.ones(n,dtype=torch.float32,device='npu')
    def op():
        return torch_npu.npu_quant_matmul(a,b,scale,output_dtype=torch.float16)
    for _ in range(10):out=op()
    ref=(a[:8].cpu().float()@b[:,:8].cpu().float()).half()
    torch.testing.assert_close(out[:8,:8].cpu(),ref,rtol=0,atol=0)
    samples=[]
    for _ in range(7):
        torch.npu.synchronize()
        t=time.perf_counter_ns()
        for _ in range(args.iters):out=op()
        torch.npu.synchronize()
        samples.append((time.perf_counter_ns()-t)/args.iters/1000)
    us=statistics.median(samples)
    rate=2*m*n*k/(us*1e6)
    print(json.dumps(dict(receipt=receipt,shape_mnk=args.mnk,wall_us=samples,
        median_us=us,int8_tops=rate,goal_ratio=rate/args.goal if args.goal else None,
        scope='single worker eager synchronized wall, not graph')))
if __name__=='__main__': main()
