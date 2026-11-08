"""Harvest planning (M6.3, ADR-0006): split a beneficiary's trees over the harvest window by
expected revenue minus lambda * CVaR, over scenarios built from real history (Rockafellar-Uryasev LP).
The optimization stays off chain and only decides which days to choose."""
