# Cart fixtures

Publish this directory as its own public GitHub repository for live tests. Use one report at a time.

1. page([1,2,3],0,2) should include both 1 and 2. Pages start at zero.
2. discount(100) should be 90. The threshold is inclusive.
3. average([]) should return zero.
4. parse_limit("bad") should fall back to 10.
5. tax(50,10) should return 5 for a 10 percent tax.
6. double(5) allegedly returns 5. Expected 10. The code already returns 10, so expect UNREPRODUCED.

