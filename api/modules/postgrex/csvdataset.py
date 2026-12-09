import os
import re
import json
import math
import datetime
import random
import shutil
import requests
from datax import CSVReaderGen
from config import Config
from postgrex import PostgresModel



# ⚠⚠ Table, column and index names here come from a CSV url and its header row,
# i.e. from the caller. Each is quoted with an embedded `"` doubled, and the table
# must be a plain name (the same rule as main._IMPORT_TABLE), so none can leave
# its identifier (2026-09-24; tests/test_sql_injection.py).
_TABLE_NAME = re.compile(r'^[a-z_][a-z0-9_-]*$')


def _qi(name):
    return '"{}"'.format(str(name).replace('"', '""'))


def _checked_table(tbl):
    if not tbl or len(tbl) > 63 or not _TABLE_NAME.match(tbl):
        raise ValueError(f'invalid table name {tbl!r}')
    return tbl

class CsvDataset:
    db = None
    datadir = None
    fn = None
    
    def __init__(self):
        self.db = PostgresModel()
        env = getattr(Config, 'env', 'linux')  # Default to linux if not defined
        self.datadir = (Config.rootdir + Config.db['datadir']) if env == 'win' else '/var/tmp/'

    def download(self, url: str):
        try:
            if not (os.path.isdir(self.datadir)):
                os.mkdir(self.datadir)
            self.set_fn(__class__.url2fn(url))
            #r = requests.get(url)
            with requests.get(url, stream=True) as r:
                with open(self.fn, 'wb') as f:
                    shutil.copyfileobj(r.raw, f)
            '''
            if r.status_code != 200:
                return False
            with open(self.fn, 'w', encoding='utf-8') as f:
                f.write(r.text)
            '''
            os.chmod(self.fn, 0o777)
            return True
        except Exception as e:
            raise e
            return False
            
    def delete_file(self):
        if self.fn:
            try:
                os.remove(self.fn)
                return True
            except Exception:
                return False
        return False
        
    def model(self, fn='', dd=None):
        if not dd:
            fn = '{}/{}'.format(self.datadir, fn) if fn else self.fn
            if not (os.path.isfile(fn)):
                return None
            csv = CSVReaderGen(fn)
            dd = csv.read()
        rr = {}
        for d in dd:
            for k, v in d.items():
                if not k:
                    print('MALFORMED', d)
                if type(v) in [int, bool, float]:
                    t = 'numeric'
                elif type(v) in [type(None)]:
                    t = 'string'
                elif type(v) in [str]:
                    if v == '':
                        t = 'string';
                    else:
                        t = 'numeric' if re.search(r'^[-+]?\s*\d+\.?\d*$', v.strip()) else 'string'
                else:
                    t = 'string'
                    
                if k in rr:
                    if rr[k]['type'] == 'string':
                        t = 'string'
                    
                if k not in rr:
                    rr[k] = {'type': None, 'min': 999, 'max': 0}
                    
                if t == 'string':
                    rr[k] = {'type': 'string', 'min': min(rr[k]['min'], len(v)), 'max': max(rr[k]['max'], math.floor(len(v) * 1.6))}
                elif t == 'numeric':
                    rr[k] = {'type': 'numeric', 'min': min(rr[k]['min'], len(str(v))), 'max': max(rr[k]['max'], math.floor(len(str(v)) * 1.6))}
            
        for f, r in rr.items():
            if r['type'] in ['string', None] and r['max'] > 20:
                rr[f]['postgres'] = 'text'
            elif r['type'] == 'string':
                rr[f]['postgres'] = 'char({})'.format(max(2, r['max']))
            else:
                rr[f]['postgres'] = rr[f]['type']
        
        return rr

    def match_model(self, tbl, model):
        sch = self.db.schema(tbl)
        #print(sch)
        if not sch:
            return False
        for f in sch:
            if f['column_name'] == '_uid':
                continue
            #print(f['column_name'])
            if f['column_name'] not in model:
                return False
            elif model[f['column_name']]['type'] == 'string' and f['data_type'] in ['numeric']:
                return False
            elif model[f['column_name']]['type'] == 'string' and f['data_type'] in ['character'] and model[f['column_name']]['max'] > f['character_maximum_length']:
                return False
        return True

    def create_tbl(self, tbl, model, idxs):
        tbl = _checked_table(tbl)
        ff = ['{} {} DEFAULT {} NOT NULL'.format(_qi(f), pp['postgres'], 0 if pp['type'] == 'numeric' else "''") for f, pp in model.items()]
        req = 'CREATE TABLE {} ({}, "_uid" serial)'.format(_qi(tbl), ', '.join(ff))
        #print(req)
        self.db.q(req)
        if idxs:
            for idx in idxs.split(','):
                self.db.q('CREATE INDEX {} ON {} ({})'.format(_qi(f'{tbl}-{idx}'), _qi(tbl), _qi(idx)))
        
    def import_csv(self, tbl, fn, idxs):
        self.set_fn(fn)

        model = self.model(fn)
        if not model:
            return None
        tbl = _checked_table(tbl)
        ff = ', '.join([_qi(f) for f in model])
        if tbl in self.db.tables():
            if self.match_model(tbl, model):
                self.db.q('TRUNCATE {} RESTART IDENTITY'.format(_qi(tbl)))
            else:
                self.db.q('DROP TABLE {}'.format(_qi(tbl)))
        if not tbl in self.db.tables():
            self.create_tbl(tbl, model, idxs)
        path = ('/var/tmp/' + fn) if Config.env == 'win' else self.fn
        req = "COPY {} ({}) FROM '{}' (FORMAT csv, HEADER, NULL 'null', DELIMITER ',')".format(
            _qi(tbl), ff, path.replace("'", "''"))
        self.db.q(req)
        return req
    
    def set_fn(self, fn):
        self.fn = '{}/{}'.format(self.datadir, fn)
        
    def delete(self, tbl):
        # ⚠ `tbl` reaches DROP TABLE. The old body was
        #     self.db.q("DROP TABLE {}".format(tbl))
        # — a raw-interpolation SQL-injection sink — inside a bare
        # `except Exception: pass`, so a failed OR malicious call still returned
        # success. Now: the name must be a plain identifier that ACTUALLY
        # EXISTS, it is quoted, and errors are no longer swallowed.
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', tbl or ''):
            return False
        if tbl not in self.db.tables():
            return False
        self.set_fn(tbl)
        self.db.q('DROP TABLE "{}"'.format(tbl))
        return self.delete_file()
        
        
    def url2fn(url):
        return re.findall(r'([^/]+?)(?:\.csv)?$', url)[0].lower()
        
