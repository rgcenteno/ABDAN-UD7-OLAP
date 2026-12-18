import re, csv, random, os, zipfile, io, sys, datetime as dt
sql = open(sys.argv[1], encoding='utf-8').read()
out = sys.argv[2]
def tuples(table):
    ms = list(re.finditer(r"INSERT INTO `%s` \(([^)]*)\) VALUES\s*(.*?);\s*\n" % table, sql, re.S))
    cols = [c.strip(' `') for c in ms[0].group(1).split(',')]
    body = '\n'.join(m.group(2) for m in ms); rows=[]; i=0
    while i < len(body):
        if body[i] == '(':
            vals=[]; cur=''; j=i+1; inq=False
            while True:
                ch = body[j]
                if inq:
                    if ch == "\\": cur += body[j+1]; j += 2; continue
                    if ch == "'":
                        if body[j+1] == "'": cur += "'"; j += 2; continue
                        inq=False; j+=1; continue
                    cur += ch; j+=1; continue
                if ch == "'": inq=True; j+=1; continue
                if ch in ',)':
                    v=cur.strip(); vals.append(None if v=='NULL' else v); cur=''
                    j+=1
                    if ch == ')': break
                    continue
                cur += ch; j+=1
            rows.append(vals); i=j
        else: i+=1
    return cols, rows
files = {}
data = {}
for t in ['categoria','proveedor','producto']:
    cols, rows = tuples(t)
    if t=='producto':
        ci = cols.index('descripcion'); cols.pop(ci); [r.pop(ci) for r in rows]
    if t=='proveedor':
        rows = [r for r in rows if r[1] != 'test']
    data[t]=(cols,rows)
    s=io.StringIO(); w=csv.writer(s, lineterminator='\n'); w.writerow(cols); w.writerows(rows)
    files[f'tienda-olap/maestros/{t}.csv']=s.getvalue()
random.seed(5162)
pc, pr = data['producto']
prods=[(int(r[0]), float(r[pc.index('coste')]), float(r[pc.index('margen')])) for r in pr]
weights=[random.paretovariate(1.3) for _ in prods]
provincias=['A Coruña','Lugo','Ourense','Pontevedra','Madrid','Barcelona','Valencia','Sevilla','Asturias','Bizkaia','Málaga','Zaragoza']
pw=[9,4,5,10,14,12,7,6,4,4,5,4]
canales=['web','tienda','telefono']; cw=[60,32,8]
d=dt.date(2025,1,1); end=dt.date(2026,11,30); vid=0; n=0
bymonth={}
while d<=end:
    base = 90 + 30*(d.weekday()>=4) + (80 if d.month==12 or (d.month==11 and d.day>=24) else 0)
    for _ in range(int(random.gauss(base, 12))):
        vid+=1; p=random.choices(prods, weights)[0]
        precio=round(p[1]*(1+p[2]/10),2)
        uds=random.choices([1,2,3,4,5],[70,18,7,3,2])[0]
        desc=random.choices([0,5,10,15],[75,12,9,4])[0]
        ts=dt.datetime(d.year,d.month,d.day,random.randint(8,22),random.randint(0,59),random.randint(0,59))
        row=[vid, ts.isoformat(sep=' '), p[0], random.randint(1,4000), uds, f"{precio:.2f}", desc,
             random.choices(canales,cw)[0], random.choices(provincias,pw)[0]]
        bymonth.setdefault(f"{d.year}-{d.month:02d}",[]).append(row); n+=1
    d+=dt.timedelta(days=1)
hdr=['id_venta','fecha_venta','id_producto','id_cliente','unidades','precio_unitario','descuento_pct','canal','provincia']
for k,rows in bymonth.items():
    s=io.StringIO(); w=csv.writer(s, lineterminator='\n'); w.writerow(hdr); w.writerows(rows)
    files[f'tienda-olap/ventas/ventas-{k}.csv']=s.getvalue()
with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
    for k,v in sorted(files.items()): z.writestr(k,v)
print(n,'ventas', len(bymonth),'meses', {t:len(data[t][1]) for t in data}, os.path.getsize(out))
