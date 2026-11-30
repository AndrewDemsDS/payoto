"""PAYOTO Advisor: an assistant that explains, from past payments, whether early payment on an invoice
looks worth it. Read-only. It never moves money and is not the bank's decision.

- evidence.py: the payment record between one seller and one customer (SYNTHETIC fixture history)
- model.py:    the late-payment score, same formula and file format as decisioning/lateness.py
- train.py:    fits that score on the synthetic history (python -m app.advisor.train)
- scoring.py:  relationship score and financing options (calls decisioning.service.quote)
- chat.py:     the chatbot (OpenRouter tool calls, or a rule-based answer without a key)
"""
