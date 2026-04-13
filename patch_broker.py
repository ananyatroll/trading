import sys
with open(r'c:\Users\User\trading_bot\core\broker_adapter.py', 'r', encoding='utf-8') as f:
    text = f.read()

import re

# Add import concurrent.futures
if 'import concurrent.futures' not in text:
    text = text.replace('import MetaTrader5 as mt5', 'import MetaTrader5 as mt5\nimport concurrent.futures')

# modify __init__ to add executor
init_old = '''    def __init__(self):
        self.initialized = False'''
init_new = '''    def __init__(self):
        self.initialized = False
        self.executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)'''
text = text.replace(init_old, init_new)

# replace run_in_executor(None, with run_in_executor(self.executor,
text = text.replace('run_in_executor(None,', 'run_in_executor(self.executor,')

with open(r'c:\Users\User\trading_bot\core\broker_adapter.py', 'w', encoding='utf-8') as f:
    f.write(text)

print('Done!')
