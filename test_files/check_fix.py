# -*- coding: utf-8 -*-
import importlib.util
kav = r'D:\SOFTWARE\Kavline\kavline.py'
test = r'D:\SOFTWARE\Kavline\test_files\test_local.txt'
n = len(open(kav, encoding='utf-8').read().splitlines())
print('kavline.py lines:', n, '(expect 4304)')
spec = importlib.util.spec_from_file_location('kavline', kav)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
print('detected encoding:', mod.detect_encoding(test))
lines, total, _ = mod.load_text_lazy(test, lang='he')
print('total lines:', total)
for ln in lines[-3:]:
    print('LINE:', ln)
print('has U+FFFD:', any('\ufffd' in ln for ln in lines))
input('\nPress Enter to close...')