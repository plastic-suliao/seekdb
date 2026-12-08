import os
for _key in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS','VECLIB_MAXIMUM_THREADS','NUMEXPR_NUM_THREADS'):
 os.environ[_key]='1'
os.environ['TOKENIZERS_PARALLELISM']='false'
from server import main
if __name__=='__main__':main()
