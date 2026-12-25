"""Compare an isolated pre-brand pilot case with the current checkout."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
BASELINE = "38e08a3ab26b9c66ae6a6ed465672707905d220c"


def snapshot(create):
    sys.path.insert(0, os.getcwd())
    from transactions import Transactions, basedir
    from app.services.import_service import ImportService
    from werkzeug.datastructures import FileStorage
    from io import BytesIO

    data = Path(os.environ['GAINZ_DATA_DIR'])
    if Path(basedir).resolve() != data.resolve():
        raise RuntimeError('Synthetic save directory was not honored')
    case = Transactions()
    if create:
        raw = (b'Operation Date,Currency Ticker,Operation Type,Operation Amount,Operation Fees,'
               b'Operation Hash,Account Name,Account xpub\n'
               b'2024-12-01T10:00:00Z,XRP,IN,1.25,0,qa-ledger,Wallet A,synthetic\n')
        importer = ImportService(str(data / 'uploads'))
        importer.import_upload(FileStorage(BytesIO(raw), filename='wallet.csv'), case)
        importer.import_native_file(str(data / 'uploads' / 'wallet.csv'), case)
        case.work_order_reviews = [dict(item_id='qa-review', decision='needs_research',
                                        note='Request earlier wallet records')]
        # The pre-brand writer used whole seconds as its only filename key.
        from unittest.mock import patch
        with patch('transactions.strftime', return_value='Y2024-M12-D01_H10-M00-S01'):
            case.save(description='Synthetic follow-up')
        case = Transactions()
    states = []
    for save in case.saves:
        saved = Transactions(save['value'])
        states.append(dict(revision=saved.revision_num, receipts=saved.import_receipts,
                           decisions=saved.work_order_reviews, description=save['description'],
                           rows=[(t.uid, t.symbol, t.quantity, t.source, t.time_stamp) for t in saved]))
    if len(states) != 2 or not case.work_order_reviews or not case.import_receipts or len(case) != 1:
        raise RuntimeError('Incomplete compatibility fixture')
    files = {str(p.relative_to(data)): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in data.rglob('*') if p.is_file()}
    print(json.dumps([case.revision_num, states, files], default=str, sort_keys=True))


def check():
    with TemporaryDirectory() as tmp:
        base = Path(tmp)
        old = base / 'old'
        archive = base / 'baseline.zip'
        subprocess.run(['git', 'archive', '--format=zip', '-o', str(archive), BASELINE,
                        '*.py', '*.xlsx', 'VERSION'], cwd=ROOT, check=True)
        with ZipFile(archive) as z:
            z.extractall(old)
        env = dict(os.environ, GAINZ_DATA_DIR=str(base / 'case'), GAINZ_INSTANCE_PATH=str(base / 'instance'))
        def run(root, create):
            code = "import runpy,sys; runpy.run_path(sys.argv[1])['snapshot'](sys.argv[2] == 'create')"
            output = subprocess.check_output([sys.executable, '-I', '-c', code, str(Path(__file__).resolve()),
                                              'create' if create else 'read'],
                                             cwd=root, env=env, text=True)
            return json.loads(output.splitlines()[-1])
        before = run(old, True)
        if before != run(ROOT, False):
            raise RuntimeError('Reopening changed a revision, decision, receipt, transaction or file')
        print('Both revisions, receipts, decisions, transaction IDs and file hashes match.')


if __name__ == '__main__':
    check()
