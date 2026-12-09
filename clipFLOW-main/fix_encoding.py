import sys, shutil
for p in sys.argv[1:]:
    t = open(p, encoding='utf-8', newline='').read()
    shutil.copy(p, p + '.bak')
    out = []
    bad = 0
    for line in t.splitlines(True):
        try:
            out.append(line.encode('cp1252').decode('utf-8'))
        except (UnicodeEncodeError, UnicodeDecodeError):
            out.append(line)
            if any(c in line for c in 'ÃÂâ'):
                bad += 1
    open(p, 'w', encoding='utf-8', newline='').write(''.join(out))
    print(p, '-> lineas sin reparar:', bad)