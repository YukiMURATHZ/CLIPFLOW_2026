import shutil
p = r'C:\ClipFlow\clipflow\static\app.js'
t = open(p, encoding='utf-8', newline='').read()
old = "fillPhase2Settings(appSettings); }; fillPhase1Settings(appSettings); }"
new = "fillPhase2Settings(appSettings); }"
print('coincidencias:', t.count(old))
if t.count(old) == 1:
    shutil.copy(p, p + '.bak2')
    t = t.replace(old, new).replace("${s.root}\\data", "${s.root}\\\\data")
    open(p, 'w', encoding='utf-8', newline='').write(t)
    print('listo')