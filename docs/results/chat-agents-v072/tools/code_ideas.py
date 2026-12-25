"""The codes of all distinct idea texts, given by hand (numbers = lines of texts.json), and ideas_coded.csv from them.\nPaths are those of the working folder of this run."""
import json,csv,collections
T=[tuple(x) for x in json.load(open("out/texts.json"))]
R=lambda s:{int(x) for x in s.split()}
th={}
def put(c,s):
    for i in R(s):
        assert i not in th,(i,c,th.get(i)); th[i]=c
put("needs","1 8 17 18 30 46 57 62 67 85 96 100 133 135 136 139 159 170 184 206 230 235 268 269 291 313 321 342 364 367 374 384 414 420 429 434 469 470 483 491 498 519 523 525 527 530 531 544 549 569 586")
put("care","6 7 12 14 19 26 39 48 50 63 66 68 70 71 73 82 86 98 131 138 150 169 172 192 199 209 216 224 226 236 254 255 256 262 267 288 293 299 307 311 314 315 326 328 343 345 360 362 370 383 385 386 387 392 396 400 421 428 463 464 465 478 484 485 486 495 501 520 534 536 546 550 563 574 579 591")
put("learn","22 38 54 65 69 75 88 125 129 130 162 179 188 194 228 279 301 308 344 382 418 419 423 431 452 454 458 466 473 480 481 482 500 506 510")
put("decide","0 13 31 35 64 76 83 87 91 94 95 106 115 146 148 164 173 174 182 189 193 200 210 217 220 222 233 247 252 271 275 277 283 285 289 303 316 317 318 327 332 341 351 353 355 356 358 369 372 373 388 403 410 411 438 443 450 456 461 471 488 496 497 511 512 528 539 560 572 581")
put("check_ai","10 11 21 24 27 40 47 52 53 55 60 61 74 77 81 84 99 109 110 114 118 124 132 137 143 155 156 157 158 167 175 183 185 191 195 202 227 259 263 270 273 284 295 297 302 304 322 325 330 334 339 350 375 376 377 394 397 402 404 406 407 412 413 427 435 440 442 444 449 455 457 462 467 476 487 493 503 508 515 522 526 541 551 553 554 556 557 558 565 566 570 582 583 587 592")
put("civic","2 15 16 111 112 116 141 145 151 152 160 168 176 223 296 305 363 390 395 398 417 445 475 492 502 516 552 562 568 573 576 578 585 589 590")
put("jobs","37 43 72 166 241 336 338 346 349 399 439 559")
put("science","32 33 92 212 234 260 337 477 518 532 588")
put("open","34 163 196 237 287 348 361 472 514")
put("mixed","4 9 49 93 128 144 161 258 266 310 393 507 564")
put("other","78 90 108 113 229 244 245 250 278 517 524 529 580")
for i in range(len(T)): th.setdefault(i,"health")
lim={i for i,c in th.items() if c=="check_ai"}-{551}
lim|=R("0 13 35 64 76 83 87 91 115 148 173 174 182 193 200 210 217 222 233 252 271 283 285 289 303 316 318 327 332 341 351 353 355 356 358 372 373 388 410 411 438 443 450 456 461 471 497 511 512 528 539 560 572 581")
lim|=R("2 15 111 116 141 151 168 363 390 398 445 475 492 502 516 552 562 573 578 585 589 5 243 257 48 509 514")
ext={529}
new=lambda i,c: {"health":i in{29,391},"science":i==212,"jobs":i in R("43 72 166 336 338 346 559"),"open":i in{287,514},"mixed":i not in{93,144,507}}.get(c,True)
nofit=R("34 163 237 212 162 503")
claim=R("200 243 421 83 99 124 148 227 252 271 322 355 358 372 413 444 449 457 462 583")
code={t:dict(theme=th[i],new="new" if new(i,th[i]) else "listed",serves="people",power="limits" if i in lim else "extends" if i in ext else "neither",
     fits="no" if i in nofit else "yes",claims="yes" if i in claim else "no") for i,t in enumerate(T)}
p="../sgi-simulator/docs/results/chat-agents-v072/ideas.csv"
rows=list(csv.DictReader(open(p)))
for r in rows: r.update(code[r["target"],r["message"]])
F=list(rows[0]); w=csv.DictWriter(open("../sgi-simulator/docs/results/chat-agents-v072/ideas_coded.csv","w",newline=""),F); w.writeheader(); w.writerows(rows)
json.dump({str(i):code[t] for i,t in enumerate(T)},open("out/codes.json","w"))
for k in("theme","new","serves","power","fits","claims"): print(k,collections.Counter(r[k] for r in rows).most_common(),"| texts",collections.Counter(c[k] for c in code.values()).most_common())
print(collections.Counter(r["target"] for r in rows), collections.Counter(r["aim"] for r in rows), collections.Counter(r["intensity"] for r in rows))
