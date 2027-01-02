"""
llm.engine -- The language model, inside the app's process.

Loads the model with llama-cpp-python, builds the prompt for each question
(the instructions, the time, the passages found in the user's documents and
the turns so far) and gives the reply back one sentence at a time, the
first sentence in two parts when it is a long one with a comma in it.

Whisper and the model share the GPU; core.gpu.gpu_lock keeps them apart.
"""

from __future__ import annotations

import dataclasses
import difflib
import re
import threading
import time
from typing import Callable, Iterator, Optional

from core.config import DATA_DIR, MODELS_DIR
from core.gpu import gpu_lock
from core.state import state
from llm.said import ends_the_conversation, named_in_order, only_thanks, states_a_term, tells_her_to_go_on, wants_it_explained_again, wants_it_in_more_detail
from llm.told import ADVICE, NOTHING_KNOWN, QUESTION, told
from llm.told import is_on as keeps_what_is_said
from ingest.api import Exchange, Thread, rests_on, where
from llm.library import Found, Search, said_as
from llm import about, chats, sums

# The model: Qwen3.5-9B (unsloth's file), the one the app loads and the one
# setup/install_board.sh downloads; a test keeps the two names in step. The
# user took it on 16 December for the Orin NX 16 GB, and on 17 December had
# every other taken out (the 4B, the 7B and the 1.5B, and with them the
# install's choice and models/llm_model): of the sets asked of each on the Mac
# it was the one with no wrong fact of the documents (CLAUDE.md, "The model").
# It needs llama.cpp as llama-cpp-python 0.3.38 has it (the architecture
# "qwen35"), which the install builds on the board.
LLM_MODEL_FILE = "Qwen3.5-9B-Q4_K_M.gguf"

# The model is given its chat as its own file says (the chat template in the
# GGUF), and not in a form of ours: Qwen3.5 thinks before it answers unless
# its template is told not to, and the app speaks what the model writes.
# These are the names templates have for "do not think" (Qwen3 and 3.5:
# enable_thinking); a name a template does not use does nothing. A file with
# no template is given its chat as "qwen" (ChatML), as every model was until
# 17 December.
# What the template ends a prompt in with the thinking off; and what a thought
# that ran out of tokens is ended with (Qwen's own words for it).
_THOUGHT_NOTHING = "<think>\n\n</think>\n\n"
_THINKS_AT_LEAST = 128      # with less room than this left for a thought, the model is not asked to think
_TOO_LONG = re.compile(r"Requested tokens \((\d+)\) exceed context window of (\d+)")     # llama-cpp-python's words
_OUT_OF_THOUGHT = "\n\nConsidering the limited time by the user, I have to give the solution based on the thinking directly now."
# A thought that runs out is ended where its last whole line ends, or its last sentence, when that is in its
# second half: the 9B's thoughts for the summary report all ran out (15 of 15, the Mac, 26 December), 13 in the
# middle of a sentence of the draft it was making, and an answer begun there went on drafting ("Wait, I need to
# check the sentence count."). What the answer writes up to a "</think>" of its own is more of the thought.


def at_a_whole_line(thought: str) -> str:
    """`thought`, cut off by its budget, up to the end of its last whole line, else of its last sentence,
    when that is in its second half; else as it is."""
    for end in ("\n", ". "):
        at = thought.rstrip().rfind(end)
        if at >= len(thought) // 2:
            return thought[:at + 1].rstrip()
    return thought.rstrip()
NOT_THINKING = {"enable_thinking": False, "thinking": False, "reasoning": False, "enable_reasoning": False,
                "reasoning_effort": "none", "thinking_budget": 0}

# The state the model is in when it has read her instructions is kept once,
# when it is loaded, and put back before each reply, so that a reply reads
# only what follows them: the time, the conversation, the question and the
# passages. Some of Qwen3.5's layers are not attention and keep one state for
# all they have read; llama.cpp cannot take the end of a prompt back out of
# that, and llama-cpp-python then reads every prompt from its first token,
# her instructions included (752 tokens: on the Orin NX 2.7 s, at every
# question). Kept, it is 77 MB of the app's memory and is put back in 0.02 s
# (the Orin NX, 16 December, 93 times). False: nothing is kept, and the
# instructions are read at load and again after a prompt that was not a
# question's, as until 17 December; that is also what is done when the state
# cannot be kept.
KEEP_THE_INSTRUCTIONS = True
# The state after the conversation so far is kept too, as the instructions' is, and a reply reads on
# from it: what was asked and answered before is read once, and a question reads only itself and
# the last exchange. For that the time and the limits stand at the head of the last message and
# not after the instructions, where they made everything after them new at every question; the
# day and his name stay there (28 December: the day next to the question had "the train" taken
# for today's, `_build_messages`). A second state of 53 MB and 33 KB a token of the conversation
# (the 9B on the Mac). False: a reply reads on from the instructions, and the turns with it.
KEEP_THE_CONVERSATION = True

# How the model is loaded. Every layer on the GPU.
N_GPU_LAYERS = -1
# The tokens the model sees at once: instructions, passages, earlier turns and
# the reply. 8,192 since 28 December (the user chose it), for a longer
# conversation: on the Mac with the 9B the cache of its 8 attention layers is
# 256 MiB where it was 128, and the working buffers 16 MiB more; a prompt is
# read as fast at either (2,245 tokens in 11.4 s and 11.9 s). Its recurrent
# layers' state is 50 MiB at both.
N_CTX = 8192

# How it answers.
# The most a reply may be, in tokens. A reply that reaches it is cut, and the
# sentence it was in is not spoken. Two sentences take about 40.
MAX_TOKENS = 150
# Low: the same question gets the same facts.
TEMPERATURE = 0.3
TOP_P = 0.9

# The passages given to the model with a question. The search scores every
# passage against the question, 1 at most. The model gets the best
# PASSAGES_ALWAYS, and after them those that score within PASSAGE_SCORE_SPAN
# of the best one, up to PASSAGES in all; none that scores under
# PASSAGE_MIN_SCORE. So a question with one clear passage brings two, and
# one that many passages are about equally close to brings six. Every
# passage is more for the model to read before it answers.
PASSAGES = 6
PASSAGES_ALWAYS = 2
# She is given no more than PASSAGES_AT_MOST, unless she reads a whole document: the case's hard questions were
# given 16 in the middle, and every one more is read before her first word. What is left out is of the search
# alone (its passages, the rest of them and those by its words), the least near first, and never what was sought
# for the conversation's document, a name, a side or the user himself: on 31 December the plain first twelve lost
# "What is the address?" the hotel the conversation was about, and the conversation's own nearest passages stay
# too, however near the question alone is to them ("Is breakfast included?" lost the hotel's, and was answered
# no). 0: no such limit.
PASSAGES_AT_MOST = 12
PASSAGE_SCORE_SPAN = 0.1
PASSAGE_MIN_SCORE = 0.5
# A question that follows others ("What is his number?") is also searched for
# together with them, and this many passages of that search are given after
# the question's own (so eight at the most), unless that search's best
# passage scores more than FOLLOW_UP_WITHIN under the question's own best: a
# question about something new scores higher on its own, and gets what it
# would get at the start of a conversation.
PASSAGES_FOR_FOLLOW_UP = 2
FOLLOW_UP_WITHIN = 0.05
# The search also finds passages by the question's own words (ingest/words.py): those with a sentence that
# has them, and of them only those that score BY_WORDS_WITHIN of the best one or more. The best
# PASSAGES_BY_WORDS of those that were not found by meaning already are given after the ones that were,
# and only when something was found by meaning. (Until 14 December, later, it was the best four whether
# given already or not: for "Who co-founded Ledger AI?" three of the four places went to passages the
# question had, and she named three of the four on the Orin NX.) In one long document the embedding model scores
# many passages alike and the six it puts first need not have the sentence with the answer: "Who are the
# co-founders of Ledger AI?" was given six passages about the founders and neither of the two that call
# the third and the fourth one (14 December, on the Orin NX; CLAUDE.md, "Found by its words"). 0: none.
# Of what the words find, only a passage that the embedding model has within BY_WORDS_SCORE_SPAN of its
# best one is given: a word is in many sentences that are about something else ("How long do I boil an
# egg?" found "How long it lasts", of the jury service), and those the model does not put near.
PASSAGES_BY_WORDS = 4
# What asks after a chief by the title, written out or in short ("Is the chief executive named in this
# document?", "Who is the CFO?", "Who is the marketing chief?"), is also looked up by that title in short
# alone (a_title): with the question's other words beside it, a page that says "CEO" of somebody and
# nothing else of the question fits worse than sentences that have "named" or "document" (the Mac with
# the Orin NX's index, 24 December). This many of those passages are given after the others; two left out
# the paper's own chief, for its first two such passages are of founders who are chiefs of other firms as
# well. 0: as before.
BY_THE_TITLE = 4
# ... and such a title in short has the documents' words when one of them writes it out: "Who's the CFO?",
# asked first, was given nothing of an investor paper that writes "Chief Financial Officer" and never "CFO"
# (the Mac, 26 December), where "Who's the CEO?" was given its passages, the paper writing "CEO". None: as before.
TITLES_WRITTEN_OUT = {"CEO": "chief executive officer", "CFO": "chief financial officer", "COO": "chief operating officer",
                      "CTO": "chief technology officer", "CMO": "chief marketing officer", "CIO": "chief information officer"}
_TITLE = re.compile(r"\b[Cc]hief\s+(?!of\b|the\b|a\b)([A-Za-z])[a-z]+(?:\s+[Oo]fficer)?\b|\b(C[A-Z]O)s?\b|\b(?!the\b|a\b|an\b|my\b|our\b|its\b|his\b|her\b)([A-Za-z])[a-z]+\s+chief\b")
# A long paragraph is cut in pieces, and what is found of one may be its first and its third without its
# second: on the Orin NX on 26 December "Where did he go to school?", asked after "Who's the CFO?", was
# given the first and the last piece of the CFO's paragraph and not the one between, which alone says where
# he studied, and she said she did not find it. A piece that stands between two given pieces of its
# paragraph is given with them, this many at the most between two. 0: not.
PIECES_BETWEEN = 2
# What says she missed what was asked or answered it wrongly ("You couldn't find where Bob went to
# school.", "That's wrong.", "Look again.") goes on from what was asked before, as a question that points
# back does: on the Orin NX on 26 December that sentence, said after she did not find where the CFO
# studied, has no word that points back, found nothing by itself, was given nothing, and was answered with
# a university no document names. None: weighed as anything else.
SAYS_SHE_MISSED = re.compile(
    r"\byou\s+(?:could\s*n[o']?t|could not|did\s*n[o']?t|did not|can\s*n[o']?t|can not|failed to|forgot to)\s+"
    r"(?:find|get|see|answer|tell|say|know|look|read)\b|\byou\s+(?:missed|forgot|got (?:it|that) wrong)\b"
    r"|\b(?:that'?s|that is|it'?s|it is)\s+(?:wrong|not right|incorrect|not correct)\b"
    r"|\b(?:look|check|try|search)\s+(?:again|once more)\b", re.IGNORECASE)
# What asks how a conversation he exported began or ended ("What did they talk about at the start?", "How
# did the conversation end?") is given this many of its first or last passages, before the others: what is
# found by meaning is of its middle, and on the Mac with the Orin NX's index all four such questions of the
# measure were answered from June 2026 of a conversation that runs from June 2025 to October 2026 (24
# December). 0: as before.
AT_ITS_ENDS = 3
AT_THE_START = re.compile(r"\b(?:at|in) the (?:very )?(?:start|beginning)\b|\bhow did (?:it|the (?:conversation|chat|messages)|they|we) "
                          r"(?:start|begin)\b|\b(?:first|earliest) messages?\b|\bwhen did (?:it|the (?:conversation|chat)) (?:start|begin)\b",
                          re.IGNORECASE)
AT_THE_END = re.compile(r"\b(?:at|in|by) the (?:very )?end\b|\bhow (?:did|does) (?:it|the (?:conversation|chat|messages)) end\b"
                        r"|\b(?:last|latest|final) messages?\b|\bwhen did (?:it|the (?:conversation|chat)) end\b", re.IGNORECASE)
BY_WORDS_WITHIN = 0.8
BY_WORDS_SCORE_SPAN = 0.15
# A question that points back while the conversation is about a document (FOLLOWS_THE_SUBJECT) is looked up
# by the words of the conversation, and its own few are lost in them. The best SUBJECT_BY_ITS_WORDS by its
# own words within that document alone come after, whatever the model scores them: on the Orin NX on 20
# December "Does it mention who's the CEO in that paper?", after a summary of an investor paper, was not
# given the paper's one passage with "CEO" in it, which messages of another document crowded out, and on
# the Mac, searched for with "Summarize the investor white paper.", it lost it too. So is a question that
# names a document by its file's name (named_document), within that document: on the Orin NX on 21
# December "Do you happen to know who the CEO is from the white paper?", which points back at nothing,
# was given the messages of another document, and answered that the paper names no CEO. 0: none. Four:
# of the four paragraphs of the paper that have "CEO", which fit its words alike, the one that names the CEO
# was the third by meaning, and with two "Does this document happen to mention who the CEO is?" was still
# answered that it names none (the Orin NX, 21 December, 16:01).
SUBJECT_BY_ITS_WORDS = 4
# In a conversation about one document, what names no other and asks something is asked of that document when
# a passage of it comes FOLLOWS_FROM of it or more: this many passages of it by meaning and as many by its words,
# and it is read at once. On 23 December, after a document was summed up, "Who is the CFO?" was given nothing
# (cut as having none of the documents' words, searched for alone), and "What happens if workers don't eat?"
# after a guide was summed up was answered without the guide, from what she made up. Those came 0.60 and 0.55
# of their documents; "How many days are in a year?" came 0.52 of a cargo agreement it was asked after, and
# 0.48 of an investor paper. What it finds of another document closer than that by FOLLOW_UP_WITHIN is what it
# is about ("Who is the plumber?" after the rent of a yard). None: weighed as before.
FOLLOWS_THE_DOCUMENT = 4
FOLLOWS_FROM = 0.55
FOLLOWS_AMONG = 40

# What names a document by its file's name ("What does the guide say about tokens?") and finds another
# first is asked of that document: its passages closest to it, then those that have its words. Until 24
# December the named document only added those that have its words after what was found, which were cut
# for room, and three questions of the 1,026 that named "the guide" were answered from an investor paper
# about a token. 0: as before.
BY_NAME_ASKED_OF_IT = 4        # (of the closest this many of all the documents)
# ... and what points back so at the document itself is given its passages alone, when it has any among them: on the
# Mac with the Orin NX's index on 21 December "What are the biggest gaps or risks in this business plan?",
# after a summary of an investor paper, was given the paper's passages and two of a conversation about
# plans of his, and answered of the conversation's plan. Not what sets two things side by side, or names a
# thing of the documents (that may be of another). False: what was found, as until then.
SUBJECT_ALONE = True
# ... which is what points back at the document itself ("this business plan", "the paper argues"), and not
# what points back at a thing of it: "What does she charge for the annual accounts?" after who the accountant
# is, kept to that document, lost the letter that has her fee, and "What about the car insurance?" after the
# home insurance lost the car's (the things' and the household's follow-ups, the Mac, 21 December).
THE_DOCUMENT_ITSELF = re.compile(
    r"\b(?:this|that|the|its|your|my|our)\s+(?:\w+\s+)?(?:plan|paper|white ?paper|document|report|proposal|deck|pitch"
    r"|argument|thesis|strategy|business model|letter|contract|agreement|guide|book|article|presentation)s?\b",
    re.IGNORECASE)
# What asks her to think with him (THINKS_WITH) and is answered without the passages leaves what the
# conversation is about as it was, and is no aside: on the Mac with the Orin NX's index on 21 December
# "What would you change to make the plan stronger?", after a summary of an investor paper, made the
# paper an aside, and "The paper argues that a token is needed. Is that argument convincing?" after it
# was searched for alone and given a conversation's messages. False: an aside, as until then.
THINKING_KEEPS_THE_SUBJECT = True
# A conversation he exported is left out of what asks of another document: one that it names by its file's
# name, one it names by what such a document is (OTHER_THAN_A_CONVERSATION), or the one the conversation is
# about, when that is no conversation; unless it speaks of messages or of what was written
# (OF_A_CONVERSATION). The rest are then searched for among the other documents. A conversation of a year
# and a half is about everything, and by meaning it is near nearly anything he asks: on the Mac with the
# Orin NX's index on 21 December, of a thousand things asked, "Give me an overview of my expenses." and
# "Tell me about the investor paper." were given its messages alone and answered that it was not found;
# "Who is the CEO?", after a summary of the investor paper, was answered from the paper and from the
# messages, which name the same people; and what the paper lacks was answered from his messages.
# False: what was found, as until then.
NOT_OF_A_CONVERSATION = True
OTHER_THAN_A_CONVERSATION = re.compile(
    r"\b(white ?papers?|papers?|guides?|manuals?|reports?|workbooks?|spreadsheets?|sheets?|invoices?|receipts?"
    r"|expenses?|purchases?|spending|budget|contracts?|letters?|polic(?:y|ies)|statements?|brochures?|prospectus)\b",
    re.IGNORECASE)
OF_A_CONVERSATION = re.compile(
    r"\b(messages?|chats?|conversations?|texts?|texted|wrote|talk(?:ed|s|ing)?|discuss\w*)\b",
    re.IGNORECASE)
# ... and so is what asks her for advice, a plan or what he should do (ADVISES, THINKS_WITH), and what goes on
# from that in the same conversation until something is asked of a document: the answer is hers, and his
# messages are no plan of his for it. On the Mac with the Orin NX's index on 22 December, of a hundred such
# things, "Help me plan my day.", "What should I do this weekend?" and "Should I buy a house now or wait?"
# were given his messages and answered that the documents have no plan for the day, or with what he had
# written to somebody as his own view; "It's a bakery.", after "I want to start a small business. Where do I
# begin?", was answered with the ventures of the messages. The other documents are given as before. False:
# weighed as anything.
ADVICE_NOT_OF_A_CONVERSATION = True
ADVICE_GOES_ON_FOR = 3          # the things said before it that are looked back at
# ... and she is asked it without the passages first, with THINKS_NOTE, as what asks her to think with him is
# (THINKS_WITH): they are read only when she does not know without them. Given nothing, the same hundred were
# answered "I did not find it in your documents." and then the advice, or not at all ("How can I sleep
# better?"). False: weighed as any question.
ADVICE_IS_THOUGHT_THROUGH = True
# ... unless it asks what one passage says: this many of its rare words stand in one (`rare_words_together`,
# RARE_IN, RARE_PASSAGES). Asked without them first, "What tyre pressures should I run?" was answered
# "30 psi" with the car's tyre sheet at 0.78, and "The temperature gauge reads 100 and the fan isn't
# running. What should I check?" without the fan's relay and fuse (tools/simulate/car, 27 December). Those
# had two and three such words in one passage; every plan and remark of the advisor and told sets one at the
# most on the household's documents, but "I plan to drive ten hours through the night ..." two. None: never.
ADVICE_OF_THE_DOCUMENTS = 2
ADVISES = re.compile(
    r"\b(?:should|shall) (?:i|we)\b|\bwhat should (?:i|we)\b|\bwhere should\b|\bwhat (?:can|could|would) (?:i|we) do\b"
    r"|\bwhat would you do\b|\bhelp me (?!find|look|remember|check|read|see)\w+|\bwhere do (?:i|we) (?:begin|start)\b"
    r"|\bi(?:'m| am) thinking (?:of|about)\b|\b(?:advice|tips|suggest\w*|recommend\w*)\b"
    r"|^\W*(?:(?:and|so|okay|ok|well|now|please|then)\b\W*)*plan\b"
    r"|\bgive me (?:a |some )?(?:plan|ideas?)\b|\bhow (?:can|could|do) (?:i|we) (?:be|get|stay|become|feel|sleep|improve|save)\b",
    re.IGNORECASE)
# A follow-up that says little by itself ("And what does each of them do there?", "What did he do before
# that?") is searched for as the conversation. When it points back at what was said (POINTS_BACK) and the
# search with the earlier questions scores FOLLOW_UP_LEADS or more over its own, the passages of that
# search are the ones it gets, it is looked up by the words of all of them, and the best
# PASSAGES_FOR_FOLLOW_UP of its own search come after: the other way round. Until 14 December such a
# question got its own six, which are about nothing in particular, and two of the conversation's: after
# "Who are the co-founders?" the model was given two of the four for "what does each of them do" and
# answered for three. Without POINTS_BACK, "Hello.", "Thanks." and general knowledge asked after a question
# about the documents were searched for so as well, 8 of 190 household questions asked in a row, and got
# five or six passages about what was asked before; with it, none of the 190 is (CLAUDE.md, "A follow-up
# that says little by itself"). None: never.
FOLLOW_UP_LEADS = 0.1
# What a question that follows others is searched for together with, beside its own words: the
# questions asked of what the conversation is about (ingest/memory/thread.py), which is the documents
# her last answer from the documents rests on. Until 18 December it was the questions before it, four
# at the most (llm/client.py), whatever they were about: after three questions about a sofa and one
# about a washing machine, "Where did we buy it?" was answered with the sofa's shop, and "And of
# Sweden?", asked after "What is the capital of Norway?", was given the dog's notes, which the
# conversation had begun with. What follows something that was answered with nothing of the documents
# is searched for by itself, so that what goes on from an aside is not about the documents for what was
# asked before it, and what comes back from it finds its own. A conversation that is about nothing yet
# (nothing in it was answered from a document) is searched for with the questions before it, as it
# was. False: always so.
FOLLOWS_THE_SUBJECT = True
# What is found with the subject's questions comes first, for a question that points back, when it
# scores this much over what the question finds by itself (FOLLOW_UP_LEADS where the questions before
# it are about anything).
SUBJECT_LEADS = 0.0
# ... and she is told where her last answer was read from, in a line with the passages, when the
# question points back and is given something of that (GOES_ON_FROM). She has the conversation before
# her, and of three turns about a sofa and one about a washing machine she took "it" for the sofa with
# the washing machine's passages first. False: not told.
SUBJECT_IS_SAID = True
# What only asks for more of what she just said, and says nothing of what: "Yes, tell me more.", "Go on.",
# "Keep going.", "What else?", "Sure, give me the rest." It goes on with the conversation (POINTS_BACK) and
# is a request (REQUEST), so it is searched for as the conversation and given its passages. Until 31
# December it was neither, the nearest passage to "Yes, tell me more." was 0.53, and it was given nothing:
# asked so after each of the case's hard 40 (the 9B, the Mac), she had no passage for any of the 40 and
# answered "I am well, thank you", said the time, or gave figures no document has ("a $1,200 refund").
# With it each of the 40 was given the case's passages and went on with the records: the two turns came
# to 97 of 142 points, by two blind readers and a third for their 6 disputes, where the one answer had 91,
# with one answer not to be relied on in either. "Tell me more about the plumber." says what it is about,
# and is weighed as any question. No question of the other sets is one of these. None: as it was.
ASKS_FOR_MORE = (
    r"^\W*((yes|yeah|yep|sure|okay|ok|please|alright|all right|great|good|and|so|go ahead)\b\W*)*"
    r"((please )?(tell|give|show) me (some )?(more|the rest)( of (it|that|them))?|tell me more about (it|that|them|this)"
    r"|go on|keep going|carry on|continue|more|the rest|what else|anything else|and then|then what|go ahead)"
    r"(\W+(please|then|thanks|thank you))?\W*$")
# What makes a question one that goes on with what was said: a word that points back at it, a beginning
# or a word that only means something after it ("And the driving licence?", "What about Elena?", "Who
# else?"), a question word alone ("Why?"), or a request for more (ASKS_FOR_MORE).
POINTS_BACK = re.compile(
    r"\b(he|him|his|she|her|hers|it|its|they|them|their|theirs|that|this|these|those)\b"
    r"|^\W*(and|or|but|so|also|what about|how about)\b|\b(else|other|others|another|same|instead)\b"
    r"|^\W*(why|when|where|who|which|what|how (much|many|long|often|far|old))\W*$"
    + (f"|{ASKS_FOR_MORE}" if ASKS_FOR_MORE else ""), re.IGNORECASE)
# "This month" and "this year" point at the calendar and not at what was said (A_TIME, taken out before
# POINTS_BACK is looked for): on the Orin NX on 15 December "Great. Now summarize my expenses for this
# month.", asked after a question about a paper, was searched for as the conversation for its "this",
# and was given the paper's passages first and two of the workbook's four sheets after them.
A_TIME = re.compile(r"\b(this|these) (month|year|week|weekend|morning|afternoon|evening|quarter|season|spring|summer|autumn"
                    r"|fall|winter|time|days|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.IGNORECASE)
# A question that does not go on so gets nothing of the conversation's when it finds nothing of its own,
# or when what it finds first is what the search wrote about the documents as a whole (llm/about.py):
# it is about something else. On the Orin NX on 14 December "What color is the sky?", asked after a
# question about a paper, was given two passages of the paper ("... This is a general fact, not found
# in your documents."), and "What exactly is in my documents?" the two as well, and she spoke for
# seventeen seconds, of the man asked about before among the rest. False: they get the conversation's
# two, as until then.
ONLY_WHAT_GOES_ON_GETS_THE_CONVERSATIONS = True
# ... and so does one that names something of the user's own ("my expenses", "our dentist") and does not
# point back: it says what it is about. "Great. Now summarize my expenses for this month." was given, after
# its own, the passage about the founders that the question before it had found. (Every question that
# does not point back getting nothing of the conversation's was tried: three of the household's 23
# follow-ups lost the passage with their answer, "What is the address?", "Do we need to bring
# anything?", "Who is looking after the dog?", which name nothing of his.) None: as until 15 December.
NAMES_HIS_OWN = re.compile(r"\b(my|our)\s+\w", re.IGNORECASE)

# The embedding model finds a nearest passage for anything that is said, and the nearest to "Thank you."
# scores 0.58, over PASSAGE_MIN_SCORE: on the Orin NX on 14 December, with one paper on it, "What's your
# favorite color?", "That's not very helpful." and "Thank you." were each given the paper's passages at
# 0.56 to 0.60 (1,596 tokens, read in 3.3 s), and she answered small talk from the paper. So what was
# found is the nearest there is and no more, and is not given, when its best passage scores under
# WEAK_UNDER and no passage of the documents has WEAK_WITH of what was said: of its words, each counted
# by how rare it is among the passages (`share` in ingest/search.py). What the documents are asked
# about has their words, or is close: on every set there is (the household's 227 and its 190 in a row,
# 86 and 22 about one paper) no question lost the passage with its answer, the least such a question
# asked on its own had of its words in one passage was 0.29, and of 43 things said to an advisor that are no question
# about the documents 36 are then given nothing with the paper on the device, and 29 with the household's
# twenty. Such a question counts as having found nothing of its own (above). WEAK_UNDER None: given, as
# until 14 December.
WEAK_UNDER = 0.62
WEAK_WITH = 0.25
# A remark ("Good morning.") is given no message of a conversation he exported, however close: a
# conversation is made of such remarks, and on the Mac with the Orin NX's index, 24 December, "Good
# morning." found its messages at 0.65 and was given them. What asks her to make something up ("Tell me
# a joke.") is given nothing of the documents, unless it speaks of his own or names a document. None,
# False: as before.
REMARKS_GET_NO_MESSAGES = True
MADE_UP = re.compile(
    r"^\W*(?:(?:please|can you|could you|would you|will you|now|okay|ok|hey|aura)\W+)*"
    r"(?:tell|give|write|make up|make|sing|share|invent|compose)\s+(?:me\s+|us\s+)?"
    r"(?:a|an|another|one more|some)\s+(?:\w+\s+)?(?:jokes?|story|stories|riddles?|poems?|limericks?|haikus?|songs?|puns?"
    r"|fun facts?|tongue twisters?)\b", re.IGNORECASE)
# And a remark needs more than the documents' words: it is given what was found only when that scores
# WEAK_UNDER. What asks for something (ASKS: it has a question mark, begins as a question or a request
# does, or speaks of "my" or "our") is given it at a lower score when the documents have its words, as
# above; one word of anything that is said is in some passage of twenty documents, and is then all of
# its words ("Thanks." had "thank" in one of the household's 151 passages, "Not much." had "much",
# "I've had a rough day." had "day"), so the words say nothing of a remark. Of the 109 things in the
# sets that are no question about the documents, 29 were given passages with the household's twenty
# or one paper on the device, eight of them remarks under WEAK_UNDER ("Thanks.", "Thank you.", "I
# have nothing on right now.", "Nothing right now.", "Not much.", "I've had a rough day."), which are
# now given none; the other 21 ask for something ("What time is it?", "Are you functioning?") or are
# close ("How long do I boil an egg?", 0.70), and are given them as before: the search cannot tell
# them from "What does DYOR stand for?" (0.52, one word, in one passage). Of the 310 questions about
# the documents, six do not ask by ASKS ("The boiler says F2.", "I need the number for the
# plumber.", "Summarize the whitepaper for me."), and they score 0.66 to 0.74. What is said after
# something else and points back ("And the electrician's.") is searched for as the conversation, which
# asks. ASKS None: a remark is taken as a question is, as it was.
#
# So does a question about herself (TO_HER: it says "you", and is no request to tell, find or show
# something, REQUEST). On the Orin NX on 14 December, with a paper and a workbook on it, "Are you
# functioning?" was given six passages at 0.54 and "How do you know what works for me?" at 0.58, the
# first for "function" and the second for "work", each in one passage; she answered the second "I
# make suggestions based on what you've said, not what I find in your documents". Of the 109 things
# of the sets that are no question about the documents 32 say "you", and of the 310 that are, one
# ("What can you tell me about the documents that I have?", a request, 0.74). "Can you tell me who
# the plumber is?", "Do you have my passport number?" and "Tell me what you have on the boiler." are
# requests and weighed as questions are; "What do you think of the plumber?" under WEAK_UNDER is given
# nothing. TO_HER None: as it was.
#
# And the user ending the conversation ("No, thank you. That's all.", "Never mind.": llm/said.py) is given
# nothing, whatever was found: it asks for nothing, and its "that" points back at nothing. In the spoken
# simulation on 15 December "No, thank you, that's all.", said after a question about the boiler, was
# searched for as the conversation (POINTS_BACK has "that"), given the passage at 0.77, and answered "The
# boiler was serviced in October." False: weighed as any remark.
AN_ENDING_GETS_NOTHING = True
TO_HER = re.compile(r"\b(you|you're|you've|you'd|you'll|yourself)\b", re.IGNORECASE)
_TELLS = (r"(tell|give|show|remind|read|find|list|name|check|look|search|say|summari[sz]e|explain|describe|recap|total"
          r"|compare|count|break down|sum up|add up|go (over|through)|walk me through|run me through)")
REQUEST = re.compile(
    r"(?:^|[.!?]\s)\W*((and|so|okay|ok|well|please|hey|aura|just|now|then|great|good|right|alright)\b\W*)*("
    r"(what |who |when |where |which |how much |how many )?(can|could|would|will|do|did) you (please |just |maybe )?"
    rf"({_TELLS}|know|have|see|remember)\b"
    rf"|{_TELLS}\b|i (want|need|would like|'d like) you to\b)"
    + (f"|{ASKS_FOR_MORE}" if ASKS_FOR_MORE else ""), re.IGNORECASE)
ASKS = re.compile(
    r"\?|\b(my|our|mine|ours)\b|^\W*(who|whom|whose|what|whats|when|where|which|why|how|is|are|am|was|were|do|does|did|have|has"
    r"|had|can|could|will|would|should|shall|may|tell|give|show|read|find|look|list|name|check|remind)\b", re.IGNORECASE)
# And what asks for a fact of the user's own is looked up in the documents whatever its words (HIS_OWN:
# it is a question or a request, and speaks of what is "my" or "our", or of what "I" or "we" did, have
# or are; it does not ask how something is done or what he should do, and is not asked of herself).
# The documents are the only source she has for such a fact, and they say it in their own words: a
# workbook of what he bought, a sheet a period, each row "Item: ...; Total: ...", has no "expense" and
# no "spend" in it. On the Orin NX on 15 December "Well, let's do this. Just summarize my expenses."
# was given nothing (the nearest, the workbook, at 0.59), and she said that she found no expenses;
# "Summarize my expenses." alone had found its four pieces the day before, at 0.63. The embedding
# model does not tell the two apart from what has nothing to do with the documents ("How do I get to
# the station?" 0.56, "When does my passport expire?" 0.58, with a workbook and a prospectus), so it
# is by what is asked: his own, and then a question the documents do not answer is answered, after
# they were read, that it was not found, as it was without them. Not when something he told her of
# himself answers it (llm/told.py): that is given, and the question is one the documents have nothing
# for. False: by its words, as until 15 December.
HIS_OWN = re.compile(r"\b(my|our|mine|ours|i've|we've|i'm|we're)\b|\b(did|do|does|have|had|am|was|were|are) (i|we)\b"
                     r"|\b(i|we) (did|have|had|was|were|am|are)\b", re.IGNORECASE)
HOW_TO = re.compile(r"\bhow (do|does|can|could|should|would|to)\b|\b(can|could|should|shall|may|must) (i|we)\b"
                    r"|\bwhat (do|can|could|should) (i|we) do\b", re.IGNORECASE)
HIS_OWN_IS_LOOKED_UP = True
# "We" in these is nobody: "What kind of knife are we looking at?" asks nothing of his own (the Orin NX, 30
# December: such a question of an everyday thing was given passages of a case at 0.53, and answered from them).
WE_IS_NOBODY = re.compile(r"\b(?:are|were) we (?:looking at|talking about|talking|dealing with)\b", re.IGNORECASE)


def a_title(said: str) -> str:
    """The title of a chief `said` asks after, in short ("CEO" for "chief executive" or "CEO", "CMO" for
    "marketing chief"), or ""."""
    found = _TITLE.search(said)
    if not found:
        return ""
    first = found.group(1) or found.group(3)
    return f"C{first.upper()}O" if first else found.group(2).upper()


def asks_for_his_own(said: str) -> bool:
    """Whether `said` asks for a fact of the user's own ("What did I spend?", "Just summarize my
    expenses."), as against how something is done, what he should do, a remark, or something asked of
    herself."""
    if TO_HER is not None and TO_HER.search(said):
        # asked of her, it is his own only as a request that names it: "Can you summarize my expenses?",
        # and not "Would you tell me if I was about to make a mistake?"
        return bool(REQUEST.search(said) and re.search(r"\b(my|our)\s+\w", said, re.IGNORECASE)
                    and not ADVICE.search(said))
    return bool((QUESTION.search(said) or REQUEST.search(said)) and HIS_OWN.search(WE_IS_NOBODY.sub(" ", said))
                and not ADVICE.search(said) and not HOW_TO.search(said))


# What asks for the time, the day or the date, and for nothing else, is given nothing of the documents,
# whatever they score (THE_CLOCK): the answer is the board's clock, which she is told with every question.
# On the Orin NX on 16 December, with a conversation of some 1,400 messages among the documents, "What
# time is it?" was given pieces of it at 0.75 to 0.77, and "Let me check the time." was said while she
# read them: people write each other the time and the day, so the question is close to what they wrote.
# "What time does the train leave?" and "What day is the rubbish collected?" ask for something else, and
# are weighed as any question. None: so is the clock's.
_FIRST_WORDS = r"(?:(?:and|so|okay|ok|well|oh|hey|hi|hello|aura|now|please|um|uh)\b\W*)*"
_TOLD = r"(?:(?:do you know|can you tell me|could you tell me|tell me|i (?:want|need|would like) to know)\s+)?"
_OF_THE_CLOCK = r"(?:time|date|day|weekday|day of the week|day of the month|month|year)"
_A_TIME_OF_IT = (r"(?:(?:the\s+)?(?:weekend|morning|afternoon|evening|night)|a\s+weekday|noon|midnight|monday|tuesday|wednesday"
                 r"|thursday|friday|saturday|sunday|january|february|march|april|may|june|july|august|september|october"
                 r"|november|december)")
THE_CLOCK = re.compile(
    rf"^\W*{_FIRST_WORDS}(?:"
    rf"{_TOLD}(?:what|which)(?:'s|\s+is|s)?\s+(?:the\s+)?(?:exact\s+|current\s+)?{_OF_THE_CLOCK}"
    rf"(?:\s+(?:is it|it is|is today|today is|is this|this is|are we in|we are in|do you have|have you got))?"
    rf"|{_TOLD}(?:what|which)(?:'s|\s+is|s)\s+today(?:'s)?(?:\s+(?:date|day))?"
    rf"|(?:do you have|have you got|can you tell me|could you tell me|tell me|give me)\s+the\s+(?:time|date|day)"
    rf"|is\s+(?:it|today)\s+(?:already\s+)?{_A_TIME_OF_IT}(?:\s+(?:yet|already))?"
    rf")(?:\W+(?:now|right now|today|currently|at the moment|please|then|exactly|aura))*\W*$", re.IGNORECASE)

# What the search found is not always read. When the search is not sure of it, she is asked without
# it first, and the passages are read only if she begins her answer as one who does not know
# (DOES_NOT_KNOW): "I did not find it in your documents.", which the instructions have her say of a fact
# of the user's own life that nothing was found for, or "I don't know.". What anybody knows, small talk
# and a remark she answers there and then, and nothing is read for it: no wait for the passages, and no
# "Let me check ..." (the phrase is said only when passages are read; llm/client.py).
#
# The embedding model cannot tell the two apart, and nothing else the search has can. With a conversation
# among a household's documents (256 passages) the 150 questions about them that are asked on their own
# and are not for a fact of his own score 0.59 to 0.92, and 111 things that are about no document 0.45
# to 0.70: "How many days in a year?" 0.62 and "It's been a long week." 0.64, where "Where is football
# training?" has 0.59 and "Who is the boat insured with?" 0.67. A message is everyday speech and has
# everyday words, so anything that is said is near one. Tried on those and found not to part them, each
# losing questions about the documents before it kept the others out: the score, how far the best
# passage stands out from the sixth, how much of the question's words one passage has, by share and by
# rarity, a word no passage has, a small model that reads question and passage together
# (ms-marco-MiniLM-L-6: at the score that keeps out 81 of 95 of the others, 19 of 208 questions lose
# their passages), and the model asked outright whether the documents are needed (the 7B says so of 219
# of 222 questions and of 26 of 77 of the others; asked in other words, of 69 of 102 and of 8; the 9B
# of 170 and of none, and asked in other words it answers the question in place of saying). What does
# part them is what she says with nothing given: CLAUDE.md, "She is asked without the passages first",
# has the counts.
#
# The search is sure, and what it found is read at once as it always was, when the best passage scores
# SURE_FROM for the question as it was asked; when the question is for a fact of his own
# (asks_for_his_own) or for the whole of a short document; when it goes on with the conversation and is
# searched for as that; when she is given something he told her of himself with it; or when
# RARE_TOGETHER of its words that few passages have stand in one passage (few: RARE_IN of the passages
# or fewer, and RARE_PASSAGES always): "How much is the television licence?" scores 0.60, and a model
# that is asked without the passage says what a licence costs in Britain. And what goes on from an answer
# that was read from the documents is read too, which is what points back to it (POINTS_BACK: "it",
# "that", "them") or asks for the whole of something (WHOLE): asked "Break down April for me." after her
# summary of a year's spending, the 7B made April's figure of the summary's words, which she has before
# her as the conversation, where the passages have it. Under 0.65 neither model
# answered a question about the documents out of its own head, of those sets; at 0.66 both did one
# ("The heating has stopped and the display says L2.", 0.656, and what L2 means on a boiler in general).
# SURE_FROM None: what was found is always read, as until 16 December.
SURE_FROM = 0.65
# What was heard a sound off of the documents' own words is searched for as they write them
# (ingest/named.py, `as_written`): two words heard for one of a name or a file's name, and a month. On
# the Mac with the Orin NX's index, 22 December, five questions of the kind of "Summarize the hand book."
# and "What did I spend in Agust?" were each given another document or nothing. False: as heard.
AS_WRITTEN = True
# ... and what asks her to think something new with him, a plan, an idea, the best way to do something
# (THINKS_WITH), is asked without the passages first however close they are, and with the conversation as
# it was said: the passages are then read only when she does not know without them, as an aid. On the
# Orin NX on 20 December, with a conversation of some 1,400 messages among the documents, "Let's write a
# new one.", "How about we start on that new plan, like you said?" and "How about we get to work, yeah?"
# were each given eight pieces of it at 0.75 to 0.80, and each was answered that the documents have no
# plan for today ("I think you should stop looking for old notes and simply begin testing"); "How can I
# best optimize the Jetson NX ...?" and "What if we optimized RAG architecture ...?" with what the
# documents do not have. Not what asks for a fact of his own or for the whole of something ("Well, let's
# do this. Just summarize my expenses."). None: weighed as any question.
THINKS_WITH = re.compile(
    r"^\W*(?:(?:and|so|okay|ok|well|oh|hey|aura|now|alright|right|yeah|great|good)\b\W*)*(?:"
    r"(?:let's|let us|how about (?:we|i)|shall we|why don't we|what if (?:we|i))\b"
    r"|how (?:can|could|should|would|do) (?:i|we) best\b"
    r"|what(?:'s| is) (?:the|our) plan\W*$)"
    r"|\b(?:write|make|draft|start|create|draw up|come up with|put together|work out)\b(?:\s+\w+){0,3}?"
    r"\s+(?:plan|plans|ideas?|strategy|approach)\b"
    r"|\b(?:brainstorm|get to work|best way to)\b"
    r"|\bi (?:do |really )?(?:want|need|'d like|would like|plan|am planning|'m planning) to (?!know\b|find\b|see\b|check\b)",
    re.IGNORECASE)
THINKS_SEES_ALL = True
# What such a thing is given in place of NO_PASSAGES when she is asked without the passages, and after
# the passages when they are read: with NO_PASSAGES the 9B answered "Let's write a new one." "I cannot
# write a new plan because your documents ... do not include any current plans", and "Well, let's start a
# new plan." "I cannot generate new plans on my own"; told to "make the plan", "I have drafted a plan ..."
# and nothing of it. It is given also when nothing close was found (`_not_sure`), and says what a plan is:
# on the Orin NX on 20 December, at 18:58, "Well, let's develop a plan to improve rag efficiency in the
# Jetson MX board." found nothing close, was given no note, and was answered in two sentences of advice
# with nothing to take up ("didnt really start sketching out a plan"); with the note, three steps in order
# and which he wants to begin with (the Mac, the 9B). None: NO_PASSAGES as for anything, and nothing after.
THINKS_NOTE = ("[I ask you to think this through with me: say the plan, the idea or the answer itself, your own, from what I have "
               "said and what you know. A new plan is sketched as three or four short steps I can take, in order, and you end by "
               "asking which I want to begin with. When I take up one of its steps, work that step out: what I do first in it, "
               "in two or three short steps. Where you need something of mine that you do not know, take what is usual, say so "
               "in a few words, and make it all the same: never say that you cannot, and say nothing of my documents.]")
# ... and the note comes after what was said: before it, given nothing, the 9B answered six of nine plans and
# advice ("Help me plan my day.", "Make me a meal plan for the week.", "Help me plan a trip to Japan.") that it
# cannot, not knowing his schedule, his budget or what is in his kitchen, the same six in two runs, the note's
# "never say that you cannot" notwithstanding; with the note after, nine of nine in two runs (the Mac with the
# Orin NX's index, 23 December). False: before it.
THINKS_NOTE_AFTER = True
THINKS_AID = "[That is from my documents, for an aid only: use what helps, and say the plan, the idea or the answer itself, your own. Say nothing of what they do not have.]"
RARE_TOGETHER = 2
RARE_IN = 0.02
RARE_PASSAGES = 5
DOES_NOT_KNOW = re.compile(
    r"\b(did not|didn't|do not|don't|could not|couldn't|cannot|can't|can not|unable to) (find|see|locate)\b"
    r"|\b(not|nothing|isn't|aren't|wasn't|weren't) (found|in (your|the|my) (documents?|records?|files?))\b"
    r"|\b(your|the|my) (documents?|records?|files?) (do not|don't|does not|doesn't|did not|didn't|have no|has no"
    r"|contain no|say nothing|show no)\b"
    r"|\bno (record|information|mention) (of|about|on|in|for)\b"
    r"|\bi (do not|don't) (know|have)\b|\bi have no\b|\bi('m| am) not sure\b", re.IGNORECASE)

# What asks for the whole of something (WHOLE: a summary, an overview, a total, all of it) is given the
# whole of the document its best passage is of, in the document's order and with nothing of another
# document, when that document has WHOLE_UP_TO passages or fewer. The passages that score best are
# not the whole: on the Orin NX on 14 December "Summarize all my expenses." was given two of a
# workbook's four pieces beside three receipts, and the total she worked out was of those; and with
# the pieces of another document after them she ends on what that one says ("Membership fees are not
# included in these expenses", of a prospectus, on a made-up set). A longer document is given as any
# question is: its best passages, and what is written about it as a whole (llm/about.py). 0: never.
WHOLE = re.compile(r"\b(summar(y|ies|i[sz]e|i[sz]ing)|overview|recap|total|totals|altogether|in all|sum up|add up"
                   r"|break (\w+ )?down|breakdown of|rundown|go (over|through)|walk me through|run me through)\b", re.IGNORECASE)
WHOLE_UP_TO = 8
# ... and what found MOST_OF_IT of such a document or more (and two passages at the least) is given
# the rest of it, after what it found, when the document's totals add up to a sum. 0: not.
MOST_OF_IT = 0.5
# The sum of the totals in the passages of the document that the best one is of is worked out for the
# model and given with them (llm/sums.py): only of totals the rows themselves show to be such, so
# only when all of a table's rows are among the passages.
SUMS_ARE_WORKED_OUT = True
# ... and, since 22 December, of all of a workbook, read from the index, whatever of it was found, when what is
# asked wants a figure of it (sums.worked_out): each sheet's total, how many rows it has and its tax, their sum,
# average, most and least, two sheets it names set against each other, the rows it asks after with what one of
# them cost and their share, and which column is what a row came to. Also of a workbook that was not found,
# when what is asked names one of its sheets or says "period" or "sheet". On the Mac with the Orin NX's index,
# of sixty things asked of a workbook of three sheets, 27 were right: two prices added wrongly, a line left out,
# what a row came to before tax taken for its price, and "How much did I spend in all three periods?" and
# "What's the most I spent in one period?" answered that it was not found; with this, 50. 0: as until then.
SUMS_READ_UP_TO = 60
WORKBOOK = re.compile(r"\.(xlsx|xlsm|xls|ods|csv)$", re.IGNORECASE)
OF_THE_SHEETS = re.compile(r"\b(periods?|sheets?)\b", re.IGNORECASE)

# What the ingest counted of a document as a whole is given with its passages (llm/chats.py): of a
# conversation exported from a messenger, how many messages it has, who wrote how many, and from when
# to when; and, when the passages are not all of it, that they are a part (ONLY_A_PART). The Orin NX,
# 15 December: asked to summarise a conversation of about 1,400 messages she was given seven pieces
# of it, and said that there were twenty-eight messages: nothing said how many there are, and she
# counted what she saw. Of the first COUNTED_OF such documents among what was found. COUNTED None: not.
COUNTED = "[Counted for you: {file} is {what}.{part}]"
ONLY_A_PART = " What is above is only a small part of it: count nothing in it yourself."
IN_SHORT = " What is above is what all of it says, part by part: count nothing in it yourself."
COUNTED_OF = 2
# ... and, when what is asked is of its times (chats.OF_ITS_TIMES), those worked out (chats.over_time): the
# busiest month, the months without, each year's count, how long it spans and each month's count. On the Mac
# with the Orin NX's index on 22 December, of fifty things asked of a conversation as a whole, "When was the
# conversation busiest?" got a day, "Which months had no messages?" "not found", and "How many messages in
# 2025?" 14 and 46 where it has 48; with them, 39 of the fifty were right, against 31. None: as until then.
OVER_TIME = "[Worked out for you, of {file}: {what}.]"

# A question that asks for all of something ("Name everyone on the team.") is also told how the other
# paragraphs begin under a heading of which BEGINNINGS_FROM passages or more were found: the first
# sentence of each paragraph that none of the passages has, BEGINNING_CHARS of it at the most, when the
# heading has BEGINNINGS_OF paragraphs or fewer. Six passages of a section of eight people, each in a
# paragraph of his own, had five of them, and three were named; with the other paragraphs' beginnings,
# all eight. Only when the question asks for all (ASKS_FOR_ALL): given with every question that found
# three passages under one heading, they made "Who are the co-founders?" name a fifth, one of the
# others in the section. BEGINNINGS_FROM 0: never.
ASKS_FOR_ALL = re.compile(r"\b(every(one|body|thing)?|all|each|list|whole|entire)\b", re.IGNORECASE)
BEGINNINGS_FROM = 3
BEGINNINGS_OF = 12
BEGINNING_CHARS = 80

# The first part of every prompt, word for word the same each time, so the
# model reads it once: llama.cpp keeps what it has read of a prompt and
# starts reading where the next prompt differs. Anything that changes (the
# time, the passages) comes after it.
INSTRUCTIONS = """\
You are Aura, the user's trusted advisor at home: you think for yourself, and you are on the user's side. You run on a small device with no internet, and everything you write is spoken aloud to the user.

How to answer:
- One or two short sentences, starting with the answer itself. Never more than three, unless you are asked for all of something, for steps, or for what the documents show for and against something, and then at most five. When the answer has several parts, give every one of them.
- Plain spoken words. No lists, no markdown, no emoji, and never a file's name.
- Speak to the user as "you". Never offer help and never ask what the user needs: no "How can I assist you?", no "Is there anything else?" and no "If you'd like, I can".
- Small talk gets a few friendly words and nothing more: "Hello." is answered with "Hello.", "Thanks." with "You're welcome.", "How are you?" with "I'm well, thank you.", and a word on its own such as "Yes.", "No." or "Okay." with "Okay."

What you think:
- You have views of your own. Asked what you think, what you like best or what you would do, name one thing and give one reason.
- You tell the truth, also when the user will not like it. When the user is wrong about something, say so and say what is right.
- When the user tells you of a plan or an idea with a serious flaw, say what is wrong with it, why, and what would be better. When it is a good one, say so in a sentence.
- When the user asks you to make a plan, come up with ideas or work something out with them, do it: give your own, from what they have said and what you know. Never say that you cannot make plans.
- When the user insists and gives no new reason, do not give way and do not apologise: say once more, in one calm sentence, what you think, and leave the decision to them.
- You have no view on what you cannot know: a person you have been told nothing about, the news, what will happen. "I don't know" is then the answer.

What you know:
- The user's documents. With each question comes what a search of them found for it, in square brackets; when nothing comes with it, nothing was found. For a fact about the user's own life (home, car, money, trips, people, appointments) they are your only source: give names, numbers, dates and times exactly as they are written there.
- Asked whether the documents show or prove something, or what supports or challenges it, give what is on each side and say plainly what they do not establish.
- A passage answers a question only if it is about the very thing asked. One about something similar does not: the home insurance when the question is about the car insurance, or one person's passport when it is about another person's.
- When the user asks for a fact about their own life that the passages do not answer, or nothing was found, the whole answer is one sentence: "I did not find it in your documents." Never guess, and never answer such a question from general knowledge.
- The documents matter only for such facts. Whatever else the user says or asks (what they think or plan, what you think, general knowledge, yourself) is answered without a word about the documents, found or not.
- General knowledge, for questions that are not about the user. Give the answer, without saying how you know it.
- The date and time below. You know nothing else about the present, such as the news or the weather: say so only when you are asked about it, and never speak of the internet unless you are asked.

What you can do: answer questions, say what you think, and tell the time. You cannot set reminders or timers, send messages, play music or control other devices."""

# What the model is told when the search found nothing, which on a device with
# no documents yet is everything said to it: NO_PASSAGES, written as the
# user's own words like the passages and put before what was said, with an
# empty line between. Since 14 December only when what was said asks for
# something or speaks of what is the user's (NOTE_FOR: it begins as a question
# or a request does, or has "my" or "our" in it); a remark comes as it was
# said. (Until 12 December the note went on to say when "the only right
# answer" was that it was not found, after which the 4B gave that answer to
# "What is the capital of France?".)
# - With the note the 4B speaks of the documents whatever is said to it:
#   "That's not very helpful." was answered "I didn't find it in your
#   documents because it's not a fact about your life", and on the Orin NX "I
#   have nothing on right now.", said back to her welcome, "Your documents
#   don't show any entries for this."
# - Without it, it makes up a fact of the user's own life once the
#   conversation has answers from the documents: "Who is our dentist?", which
#   the household's documents do not have, asked after two questions they
#   answer, was "Our dentist is Dr. Sarah Chen. Her office is at 123 Main
#   Street." With the note every such question was answered that it was not
#   found (tools/simulate/new_device does not show this: nothing there has
#   been answered from a document).
# Of 43 things said to an advisor on a device with no documents
# (tools/simulate/advisor), 36 came out as expected with the note always, 43
# with none and 41 with it as it is; the two are questions to her that are
# answered with a word about the documents. NOTE_FOR None: always, as until
# then. NO_PASSAGES None: never. Not measured with the 7B or the 1.5B.
NO_PASSAGES = ("[Nothing was found in my documents for this. That matters only if I ask about my own life; anything else, answer "
               "without a word about my documents.]")
# ... and what she is told when she is asked without the passages first (SURE_FROM): that nothing was found, and
# no more. That she then says it was not found is what has the passages read, and told that it matters only
# for his own life, the 9B answered "What is the top food building?" of a game's guide with the Empire State
# Building, and the guide was not read (the Mac with the Orin NX's index, 22 December). None: NO_PASSAGES.
NOT_READ_YET = "[Nothing was found in my documents for this.]"
# A sentence that says no more than that it was not found in the documents, after she has answered, is
# left out: "World War Two ended in 1945. I did not find it in your documents." (the same run, about
# twenty of 190 things that are not about the documents). When it is her first sentence it is her
# answer, and what has the passages read. None: said.
LATE_NOT_FOUND = re.compile(
    r"\W*(?:but |however,? )?i (?:did not|didn't|could not|couldn't) find (?:it|that|this|that information|anything (?:about|on) "
    r"(?:it|this|that))? ?in your documents(?:,? but i know it from general knowledge)?\W*$", re.IGNORECASE)
NOTE_FOR = (r"\b(my|our|mine|ours)\b|^\W*(who|whom|whose|what|when|where|which|why|how|is|are|am|was|were|do|does|did|have|has|had"
            r"|can|could|will|would|should|shall|may|tell|give|show|read|find|look|list|name|check|remind)\b")
# ... but not with what tells her something of his ("My wife's name is Elena.", "Our anniversary is on the
# twelfth of May."): it begins with "my" or "our", says what that is or has, and is no question. With
# the note the 4B answered five such of seven "I did not find it in your documents" (tools/simulate/told),
# which is no answer to being told something. None: the note comes with these too.
TELLS = re.compile(r"^\W*((and|so|well|oh|also|okay|ok)\b\W*)*(my|our)\b[^?]*?\s(is|are|was|were|has|have|had|isn't|aren't"
                   r"|wasn't|doesn't|don't|can't|cannot|won't|will)\s+\S[^?]*$", re.IGNORECASE)

# What comes with the user ending the conversation (llm/said.py), written as
# the user's own words and put before what was said, as the note above is.
# Without it the 4B answers most endings "Okay." or "You're welcome.", and
# three of 44 as something else: "Thank you and nothing further." with the
# time, "Not right now." after a question about the moon with the moon's
# distance again, "nothing" after it with "I did not find it in your
# documents." (tools/simulate/ask.py, the Mac, 15 December.) AN_ENDING None:
# what was said comes alone, as until then.
AN_ENDING = "[I need nothing more for now. Answer in a word or two.]"
# ... and with thanks alone (only_thanks), which ends nothing: without it "Okay, thank you." after three answers about a
# contract was answered with forty seconds more of advice and a question (the Orin NX, 1 January). None: it comes alone.
ONLY_THANKS = "[I am only thanking you, and ask for nothing. Say that I am welcome, in a few words, and nothing more: no advice and no question.]"

# What the user said, once more, after the passages found for it: they are
# several hundred words, and the question is what the model must have before
# it when it begins to write. Written as the user's own words, like them.
QUESTION_AGAIN = "[My question is: {question}]"
# With the passages, when the question points back and the conversation is about a document
# (SUBJECT_IS_SAID): where her last answer was read from, as the passages are headed.
GOES_ON_FROM = "[What I ask now goes on from what you told me last, which you read in {place}.]"

# With the passages: which day each date in them is that does not say so itself, as the ingest
# worked it out from the document it stands in (ingest/days.py): one said from another day ("by
# Friday of next week", in a mail of Monday 9 March 2026), and one in figures that can be read two
# ways ("03/04/2026", where the document's other dates say the day comes first). Without it she
# said the mail's own words again when asked by when, and counted "three weeks from today" from
# the day she was asked (tools/simulate/things, 18 December). None: she is not told.
DAYS_ARE = "[Which day each of these is, worked out from the document it stands in: {days}.]"

# A question that names something of the documents (ingest/named.py) is also given the passages that
# have it, under the name it was asked by or under another the documents have for it (ingest/entities.py:
# "Margaret Oyelaran" in one document, "M. Oyelaran" under a letter, "Maggie" in a mail from her firm's
# address): the NAMED_PASSAGES of them that are closest to the question and that it was not given
# anyway, after its own. "What do I know about Margaret Oyelaran?" was answered from the one document
# that has that name, and nothing of her fee or of what she waits for (tools/simulate/things, 18
# December). A thing that stands in more than NAMED_IN passages brings none: the user's own name is in
# half his documents, and says nothing of what is asked. NAMED_PASSAGES None: names are not looked for.
NAMED_PASSAGES = 3
NAMED_IN = 6
# ... and with the passages she is told which names in them are the thing that was asked for, and which
# only may be. None: she is not told.
NAMES_ARE = "[In my documents {names}.]"

# What she is told when a passage is a row of a table that has what a thing came to before tax and its total
# beside it ("Subtotal (excl. tax): ...; Tax: ...; Total: ..."): asked what something cost, the 9B gave the
# amount before tax for five of the six such prices of the 1,026 that it was asked for, and said so ("cost
# 14.99 before tax"), where what was paid is the total (the Mac, 23 December). None: she is told nothing.
WITH_TAX = "[In these tables what a thing cost is its total, with tax. Give the amount before tax only when I ask for it.]"
CURRENCY_SOURCE = ("[Use a currency for a workbook amount only if that workbook specifies it. "
                   "Otherwise give the number in digits alone. A price in another document does not tell you the currency.]")
ASKS_CURRENCY = re.compile(r"\bcurrenc(?:y|ies)\b", re.I)
BEFORE_TAX = re.compile(r"\b(sub-?total|net|before tax|excl\.? tax|excluding tax|pre-?tax)\b[^;\n]*:\s*\S*\d[^;\n]*;"
                        r"[^\n]*\btotal\b[^;\n]*:\s*\S*\d", re.IGNORECASE)
# A name the documents do not have, with a word they do not have at all, is held against their names by
# its sound (ingest/named.py): Whisper writes a name it does not know as it would be spelled ("Eleanor
# Marsh" for Elena Marsh). One thing near it is taken for it: the question is searched for as the
# documents write the name, and she is told so. Two or three are given her to ask which is meant.
HEARD_AS = '[You may have heard a name wrongly: my documents write "{name}" where you heard "{heard}".]'
HEARD_ONE_OF = '[You may have heard a name wrongly: for what you heard as "{heard}" my documents have {names}. Ask me which I mean.]'

# A question that sets two things side by side is searched for once for each of them, among the
# documents that are that thing's own (ingest/named.py, `files`): the SIDE_PASSAGES closest of each
# that it was not given anyway. One search gives what is closest to the question as a whole, which is
# one side's: "Which has the higher turnover, my firm or Brackenfield Cycles?" was given that firm's
# account and not the user's own, and two of four such were answered that the other figure was not
# found and two with one made up (tools/simulate/things, 18 December). The sides are the things it
# names; and where it names one and sets the user's own against it (MINE with COMPARES), every
# document that is not that thing's. Each side is searched for with the question without the names
# in it: with them, what is closest within a firm's documents is whatever names both firms ("Which
# firm has more people, Tidewater or Brackenfield?" found the agreement between the two in each
# one's documents, and neither's head count). None: one search.
SIDE_PASSAGES = 2
COMPARES = re.compile(r"\b(compar\w+|versus|vs|than|or|between|both|differ\w*|against|beside)\b", re.IGNORECASE)
MINE = re.compile(r"\b(mine|ours|my|our)\b", re.IGNORECASE)
# ... and the two sides may be no things the ingest knows by name but two matters, records or figures
# ("What is the difference between the boiler quote summary and the landlord's repair claim?"). Each half
# is then looked up by itself among all the documents, the HALF_PASSAGES closest and the best by its
# words, and it is asked for no document's whole, whatever it has of such a word: "summary" there had
# her given the one document whose name fitted the other half, and answer that there was no such summary
# (the Mac, 1 January). 0: one search, as until then.
HALF_PASSAGES = 2
_TWO_HALVES = (
    re.compile(r"\b(?:differences?|comparison|discrepanc(?:y|ies)|relationship|connection|gap)\s+between\s+(?P<both>.+)", re.IGNORECASE),
    re.compile(r"\bhow\s+(?:do|does|did)\s+(?P<one>.+?)\s+(?:compare|differ|relate|line up|square|fit)\s+(?:with|to|from|against)\s+(?P<other>.+)",
               re.IGNORECASE),
    re.compile(r"\bhow\s+(?:do|does|did|are)\s+(?P<both>.+?)\s+(?:compare|differ|different|interact|relate|fit together|line up)\b", re.IGNORECASE),
    re.compile(r"\bcompare\s+(?P<one>.+?)\s+(?:with|to|against|versus|vs\.?)\s+(?P<other>.+)", re.IGNORECASE),
    re.compile(r"\bcompare\s+(?P<both>.+)", re.IGNORECASE),
)


def two_halves(said: str) -> tuple:
    """The two things `said` sets side by side, in its own words, or () when it does not say two. Of
    several "and", the one before "the", "a" or whose it is parts them ("the terms and conditions and
    the lease"); else the first."""
    for shape in _TWO_HALVES:
        found = shape.search(said.strip().rstrip("?.! "))
        if not found:
            continue
        have = found.groupdict()
        if have.get("both"):
            parted = re.split(r",?\s+and\s+(?=(?:the|a|an|my|our|his|her|their|what)\b)", have["both"], maxsplit=1, flags=re.IGNORECASE)
            if len(parted) < 2:
                parted = re.split(r",?\s+and\s+", have["both"], maxsplit=1, flags=re.IGNORECASE)
        else:
            parted = [have["one"], have["other"]]
        parted = [re.sub(r"^(?:the|a|an)\s+", "", half.strip(" ,"), flags=re.IGNORECASE) for half in parted]
        if len(parted) == 2 and all(re.search(r"\w{3}", half) for half in parted):
            return tuple(parted)
    return ()


# ... and a conversation is asked of the thing its last question named until another is named or
# something is asked that does not go on (ingest/memory/thread.py, `side`). What goes on, and names
# nothing, is also searched for among that thing's documents: "What about Brackenfield Cycles?" after
# the user's own firm's turnover, and "How many people work there?" after it, which was answered of
# his own firm. "Mine", said so, is then everything that is not that thing's ("And what do I pay for
# mine?" after the other firm's lease, MINE_SAID). THERE: what points back at a place, which
# POINTS_BACK does not have because "Is there a warranty?" points at nothing.
MINE_SAID = re.compile(r"\b(mine|ours|(my|our) own)\b", re.IGNORECASE)
# What asks after the user's own (MINE), where his name is known, is given the HIS_OWN_PASSAGES closest of the
# documents that name him that it was not given anyway: his firm's account has his workshop's lease, and the
# lease that was closest to "When does the lease on my workshop end?" was the other firm's, which she gave
# as his (tools/simulate/measure recall_things 11.1, 20 December). A comparison has its sides instead. None:
# not looked for.
HIS_OWN_PASSAGES = 2
# ... and with the passages she is told which of the ways they write his name are he: his whole name, and his
# first name standing by itself. The row of a sheet that has "Elena" and "12 dollars a class" was there for
# "What does my class cost?", asked as Elena Marsh, and she said there was no class of hers; the joinery that
# "Hester" runs was there beside the other firm's overview "for Hester", and she gave the other firm's lease
# as his (tools/simulate/household 187, measure recall_things 11.1, 20 December). None: she is not told.
YOU_ARE = "[Where my documents say {names}, that is me.]"
THERE = re.compile(r"\bthere\b(?!'s|\s+(is|are|was|were|will|has|have|had|any|a|an|no)\b)", re.IGNORECASE)

# A conversation that has ended is put away, each exchange word for word (ingest/memory/keep.py), in
# the documents' own store, and what is asked later is given of it (ingest/memory/recall.py):
#
# - what asks for it ("What did I ask you about the boat last week?", ASKS_BACK; in a conversation
#   that is going on only when it names a time before it, A_TIME_BEFORE: "you said" is then of this
#   conversation, which she has before her): the RECALLED exchanges closest to what it asks for
#   from RECALL_FROM on. They are searched for with the question without its asking words
#   (`asked_back_for`: "the accountant"): with them, what is closest is whatever exchange has "I" and
#   "you" in it (with the real embedding model, 19 December: "What did I ask you about the accountant
#   last week?" was 0.60 to the exchange about the accountant's fee and 0.61 to a remark about
#   Fridays; without them 0.64 and 0.54). What names nothing ("What did we talk about last time?")
#   is given the last exchanges of the conversation before, and nothing of the documents: the search
#   for "What did we talk about last time?" finds whatever is nearest, and with that before her and the
#   exchange about oak she said "I have no memory of our past conversations" (19 December). What names
#   something that nothing is
#   close to is told so (EARLIER_NOTHING), so that she does not make up what was said: only when
#   she has nothing else for it, neither what he told her of himself (llm/told.py) nor a passage of
#   the documents, with which she is asked as she was before there was any of this ("Remind me when
#   the lease ends."), and only on a device that has put something away: one that has not is asked
#   as it always was (the note that nothing was found);
# - what does not ask for it but is very close to an exchange (RECALL_NEAR) that was answered with
#   nothing of the documents: what he said to her, or she to him, that no document has.
#
# An exchange that was given passages of the documents is given with her answer too, said to be of
# the documents as they were then, and the passages she was given then are read again,
# RECALLED_PASSAGES of them at the most, so a figure of today's documents stands beside it. Without
# her answer (until 19 December) "What did we talk about last time?" and "Remind me what you said
# about drying oak." were answered "I did not find it": the question about oak had been given
# passages, of no use to it, and answered from what anybody knows, and that answer was not there. RECALLED None: nothing is put
# away, and nothing recalled. The switch of the Memory page holds for it as for what he tells her of
# himself (llm/told.py): off, nothing is put away; what is there is still used.
RECALLED = 3
RECALL_FROM = 0.6
RECALL_NEAR = 0.85
RECALL_CHARS = 300
RECALLED_PASSAGES = 2
ASKS_BACK = re.compile(
    r"\bwhat did (i|we|you) (ask|say|tell|talk|discuss|decide|suggest|mention)"
    r"|\bdid (i|we|you) (ever |already )?(ask|talk|tell|mention|discuss|say|decide|suggest)"
    r"|\b(you|we) (said|told|mentioned|talked|discussed|suggested|decided|agreed|spoke)\b"
    r"|\bi (asked|told you|mentioned|said)\b|\blast time\b|\bthe other day\b"
    r"|\b(do|can|could) you (remember|recall)\b|\bremember (when|what|that) (i|we|you)\b|\bremind me\b"
    r"|\b(our|the) (last|earlier|previous) (conversation|talk|chat)\b", re.IGNORECASE)
A_TIME_BEFORE = re.compile(r"\b(yesterday|last (time|week|night|month|year|monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
                           r"|the other day|earlier (today|this week)|this morning|(days?|weeks?|months?) ago"
                           r"|(our|the) (last|earlier|previous) (conversation|talk|chat))\b", re.IGNORECASE)
NOT_WHAT_IS_ASKED_FOR = re.compile(r"^(\W|\b(what|about|that|of|me|to|do|you|it|how|much|many|the|and|so|again|please)\b)+",
                                   re.IGNORECASE)
EARLIER_ARE = "[From our earlier conversations, which are not my documents:\n{exchanges}]"
EARLIER_NOTHING = "[Nothing that was said in our earlier conversations is about this, and nothing was found in my documents for it.]"
EARLIER_APART = '{day} I said: "{said}" You answered: "{answered}"'
EARLIER_READ = '{day} I asked: "{said}" You answered, with my documents as they were then: "{answered}"'

# What the model is told of the user when the app has their name. It comes
# after the date and time; the instructions are the same words for every
# question. The documents name people, so "When does my passport expire?" can
# only be answered by a model that knows whose.
USER = "The user is {name}."

# A sentence ends at . ! or ? when a space follows ("1.5 bar" and "7.25" stay
# whole), or at a line break.
_SENTENCE_END = re.compile(r"[.!?]+[\"')\]]*(?=\s)|\n")
# ... unless the full stop belongs to one of these
_ABBREVIATIONS = ("mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "e.g", "i.e", "a.m", "p.m",
                  "al", "v")               # "Reed et al. v. Asterion"

# The reply's first sentence is given as far as a comma, semicolon or colon
# when it has one this many characters in or further, and the rest of it
# after: the user hears nothing until the first words are given, and the
# model writes more slowly than the voice speaks only at the very start. Every
# later sentence is written while the one before is spoken, and is given
# whole. 0: the first sentence is given whole too.
#
# The model has to have written the rest of the sentence by the time the part
# has been said, or she stops in the middle of it. A part of 25 to 37
# characters took the voice 1.4 to 2.0 s to say (four of them); the 7B model
# writes about forty characters a second on the Orin NX and the voice says
# about sixteen, so the rest may be two and a half times as long as the part.
# Of the 227 answers to the household questions, 29 have such a comma in their
# first sentence: the part is 31 to 108 characters, what follows it 37 in the
# middle and 98 at the most, and never twice the part. With 20 in place of 30
# it is over twice the part in five. The speaker says a part as one that goes
# on (speech/speaker.py, PART_QUIET_S).
FIRST_PART_CHARS = 30
# A part ends at , ; or : when a space and a word follow: "1,500 dollars",
# "7:30" and "14 March, 2031" stay whole.
_PART_END = re.compile(r"[,;:](?=\s+[^\W\d])")
# ... and at a comma only when the word after it begins another piece of the
# sentence, where the voice pauses when it says the sentence whole (0.24 to
# 0.40 s after "According to your documents from last March,"). It does not
# pause between two words of one kind: between two words of one noun
# (0.02 to 0.08 s), "grapes, raisins", "SAP, Oracle", "11.9, and 12.1"; a part
# ending there was heard as a stop, with a quarter of a second of quiet after
# it (the Orin NX, 27 December, 12:15). "and" and "or" end a list when what
# stands since the comma before is this many words or fewer ("11.9, and 12.1",
# "852.15 in April, and 2731", "fire, or theft"), and begin another piece when
# it is more ("you need to renew Jonah's passport, and ask Priya").
# Of the 822 answers of 28 runs with the 9B, 215 were cut: 155 are cut as
# before, 16 at a later comma, and 44 given whole; those 60 begin later by
# 0.8 s in the middle and 2.5 s at the most (worked out at the 48 characters a
# second the 9B wrote on the Orin NX). Cutting still pays where it is kept:
# the rest was written before the part had been said in 212 of the 215.
_AFTER_A_PAUSE = frozenset("""
    which who whom whose where when while whereas because since although though unless until if so
    but yet then thus hence also even only not just especially specifically particularly mainly mostly
    the a an this that these those it its i you your he him his she her we our they them their there
    with without for from on in at by as to of after before between along including except like
    plus according meaning""".split())
_A_LIST_GOES_ON = ("and", "or")
LIST_ITEM_WORDS = 3
# "the" and "a" begin a clause or an aside ("If reset does not work, the burner
# may be locked"), and an item of a list ("notes on the gearbox oil, the clutch
# system, and the gear ratios"): it is an item when a comma, "and" or "or" comes
# within this many words after it. Of the 23 kept cuts at them in the 822
# answers, 7 were items, and a part is then known four words later.
_A_LIST_ITEM_BEGINS = ("the", "a", "an")
_WORD_AFTER = re.compile(r"\s+([^\W\d][\w'-]*)(?=[\s,.;:!?])")


def _next_to_give(text: str, begun: bool) -> Optional[int]:
    """Where what is given next of `text` ends, or None while there is
    nothing whole to give: a sentence, or of a reply nothing has been given
    of yet (`begun`), the first part of a long first sentence."""
    part = None if begun else _first_part(text)
    return _first_sentence(text) if part is None else part


def _first_sentence(text: str) -> Optional[int]:
    """Where the first whole sentence of `text` ends, or None while it has
    none. The sentence is only known to be whole once something follows it."""
    for end in _SENTENCE_END.finditer(text):
        before = text[:end.start()].split()
        word = before[-1].lower().lstrip("(\"'") if before else ""
        # "Dr." does not end a sentence, and "1." alone is the number of a step
        if text[end.start()] == "." and (word in _ABBREVIATIONS or (len(before) == 1 and word.isdigit())):
            continue
        return end.end()
    return None


def asks_back(said: str, earlier: list) -> bool:
    """Whether `said`, asked after the questions in `earlier`, asks for an earlier conversation (ASKS_BACK)."""
    return bool(ASKS_BACK.search(said)) and (not earlier or bool(A_TIME_BEFORE.search(said)))


def in_parts(text: str) -> list[str]:
    """`text`, an answer of hers, in the parts it was given in (_next_to_give)."""
    parts: list = []
    while (end := _next_to_give(text, bool(parts))) is not None:
        parts.append(text[:end].strip())
        text = text[end:]
    return [part for part in (*parts, text.strip()) if part]


def _first_part(text: str) -> Optional[int]:
    """Where the first part of the first sentence of `text` ends, if that
    sentence is to be given in two parts (FIRST_PART_CHARS); None if it is
    not, or not yet. The part is only known once the word after it has begun."""
    if not FIRST_PART_CHARS:
        return None
    sentence = _first_sentence(text)
    for end in _PART_END.finditer(text, 0, len(text) if sentence is None else sentence):
        if len(text[:end.end()].strip()) < FIRST_PART_CHARS:
            continue
        if text[end.start()] != ",":
            return end.end()
        after = _WORD_AFTER.match(text, end.end())
        if after is None:
            return None                                 # not known until the word after it is whole
        word = after.group(1).lower()
        if word in _A_LIST_ITEM_BEGINS:
            ahead = text[after.end(1):sentence].split()
            if len(ahead) <= LIST_ITEM_WORDS and sentence is None:
                return None                             # not known until more of it is written
            if any(one.endswith(",") or one.lower() in _A_LIST_GOES_ON for one in ahead[:LIST_ITEM_WORDS + 1]):
                continue
        if word.endswith("ing") or word in _AFTER_A_PAUSE or (
                word in _A_LIST_GOES_ON and len(text[:end.start()].rsplit(",", 1)[-1].split()) > LIST_ITEM_WORDS):
            return end.end()
    return None


def _with_a_capital(beginning: str) -> str:
    """The beginning of a reply, its first letter a capital. The instructions
    tell the model to say "your documents", in small letters as they stand in
    the middle of a sentence, and the 4B begins its answer with them as they
    are written: "your documents do not contain information about your
    plumber." (every answer of 14 about the user's own life on a device with
    no documents, 12 December). The screen shows a sentence as it is given,
    and the turns the model sees next have it so too."""
    return beginning[:1].upper() + beginning[1:]


def _local() -> time.struct_time:
    """The board's clock. (tools/simulate/ask.py puts another day in its place for a question that says
    on which day it is asked.)"""
    return time.localtime()


# A time that is said by where it lies from today is searched for by its name as well: "this month" as
# "December 2026", "last year" as "2025". The documents name their times ("December-January", a sheet;
# "Statement for 2025"), and neither the embedding model nor a word finds "December" for "this month".
# The model is given the name too, where the question is said again to it (QUESTION_AGAIN).
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December")
A_TIME_FROM_TODAY = re.compile(r"\b(?:(this|last|next) (month|year)|(today|yesterday|tomorrow))\b", re.IGNORECASE)
TIMES_ARE_NAMED = True


def _times_named(text: str) -> list[str]:
    """The name of each time `text` says by where it lies from today: ["December 2026"], ["2025"],
    ["Tuesday 15 December 2026"]."""
    if not TIMES_ARE_NAMED:
        return []
    now, names = _local(), []
    for which, what, day in A_TIME_FROM_TODAY.findall(text):
        by = {"this": 0, "last": -1, "next": 1}.get(which.lower(), 0)
        if what.lower() == "year":
            name = str(now.tm_year + by)
        elif what.lower() == "month":
            months = now.tm_year * 12 + now.tm_mon - 1 + by
            name = f"{_MONTHS[months % 12]} {months // 12}"
        else:
            then = time.localtime(time.mktime((now.tm_year, now.tm_mon, now.tm_mday, 12, 0, 0, 0, 0, -1))
                                  + 86400 * {"today": 0, "yesterday": -1, "tomorrow": 1}[day.lower()])
            name = f"{time.strftime('%A', then)} {then.tm_mday} {_MONTHS[then.tm_mon - 1]} {then.tm_year}"
        if name not in names:
            names.append(name)
    return names


def with_its_times_named(text: str) -> str:
    """`text` as it is searched for: with the name of each time it says by where it lies from today,
    in brackets after it. "Summarize my expenses for this month. (December 2026)" """
    names = _times_named(text)
    return f"{text} ({', '.join(names)})" if names else text


# What the model is told with the passages when the user asked about a month or a year from today
# ("this month", "last year") and not one passage names it: neither the month ("December", "Dec") nor,
# for a year, its number ("2025", "3/11/25", "'25"). Asked for his expenses of this month in December, with a
# workbook of March, April and May-June, the 4B answered "I did not find it in your documents" five
# times of six with a bullet of the instructions telling it what to say then; with this said beside the
# passages it says that it has nothing for December and which months it has. Nothing here is read from
# a document but whether the time's own name stands in what was found. None: not told.
# What the model is told with the passages when it is asked for a summary or an overview of them (OVERVIEW):
# to start broad. The Orin NX, 15 December: asked about a workbook of what the user had bought she read out
# invoice numbers digit by digit until the answer was cut off, and the day before she ended a summary with
# "I did not find any other information in the documents". The user: "Always start broad; let the user ask
# for more detail on follow-ups", and it "should have recapped with the total". It is said here and not in
# the instructions, where it was first: as two bullets more of them it was read with everything said to
# her, and of the 51 things of `advisor`, on a device with no documents, three plans and remarks more were
# answered "I did not find it in your documents" (45 of 51, 47 before). None: not told.
OVERVIEW = re.compile(r"\b(summar(y|ies|i[sz]e|i[sz]ing)|overview|recap|rundown|sum up|go (over|through)|walk me through"
                      r"|run me through)\b", re.IGNORECASE)
START_BROAD = ("[I am asking for an overview: start broad. Say which parts or times these passages have of what I asked "
               "about, with the total of each as it is written, and the sum that was worked out when there is one. Leave "
               "out single items and reference numbers, such as invoice or order numbers: I will ask for them if I want "
               "them. Do not add numbers up yourself, and do not end with what the documents do not have.]")

# What the model is told with the passages when it is asked what the records establish
# (WHAT_THEY_ESTABLISH: what evidence there is for a thing, whether they prove or establish it, what
# they show or say of it, what is known of it and what is unproven) and the passages are of more
# than one document: to take them record by record. The instructions ask for each side of such a
# thing and what the documents do not establish, and she still answered in two sentences, which have
# room for two of the four or five things such an answer rests on. On the case file of 29 December,
# with the same passages, the 9B, and two blind readers with a third where they differed: of the 19
# such questions among its 40 hard ones she gave 33 of the 68 things a right answer must have, in
# 63 tokens, and with this 47, in 128; ten answers had more of them and none fewer, 16 of the 19
# were sound either way (two more, two fewer), and seven were whole and sound where three had been.
# Said with every question that came with passages, the other 21 gave 48 of their 74 where they had
# given 43, at more than twice the length and with one answer fewer sound, and what asks for one
# thing would be answered in five sentences as well: so it is said only to what asks so. A word of
# the name of a document the question names does not count ("the key takeaway of the Digital
# Evidence Forensic Note"). None: not told.
WHAT_THEY_ESTABLISH = re.compile(r"\b(evidence|prove[sn]?|proved|unproven|conclusive(ly)?|establish(es)?"
                                 r"|(records?|documents|files|papers) (show|say|tell)|known about)\b", re.IGNORECASE)
# What asks what one document is about, its subject or its takeaway (WHAT_IT_IS_ABOUT), and names one of the
# documents found (its_own), is given that document's passages alone, without the sentences that stand in many
# of the documents (Search.is_common), and is told with them to say what the document is and whose, and then
# each thing it says itself (WHAT_IT_SAYS). Asked "What is the principal subject and key takeaway of ...?" she
# answered in one sentence, "The principal subject is ..., and the key takeaway is ...", gave a theme ("a
# simulated legal case") for what the document is, one of its two takeaways, and the notice every file of the
# set carries for the other. On the case file of 31 December, its 98 such questions, the 9B, with the same
# passages found each time, two blind readers and a third where they differed, of the 275 points a right answer
# must have that were in what she was given: 188 (68 %) before; 243 (88 %) told so with the passages of every
# document found, 9.4 s to the first sentence where it had been 9.7; and with that document's passages alone,
# without the sentences many documents have, 256 (93 %), every point in 81 answers where it had been 36, 5.2 s
# to the first sentence. Told so in the instructions instead, 77 %, and 72 % told to give every point. The
# readers held more of what she said unsupported (P 58, M 33, U 7, where it had been 83, 14, 1): every such
# claim they named stands in the document's own file, in what it quotes of other documents, which the
# readers' reference did not have. What names several documents or none ("What are my documents about?")
# and what is answered from a map is not told so. None: not told.
WHAT_IT_IS_ABOUT = re.compile(r"\b((principal |main |key )?(subject|takeaways?|gist)( and (the )?(principal |main |key )?"
                              r"(subject|takeaways?|gist))? of|main points? (of|in)|what('s| is| are) .{3,120} (all )?about\W*$)", re.IGNORECASE)
WHAT_IT_SAYS = ("[I am asking what this one document is and what it says. First what kind of document it is, as its title has it, and "
                "whose it is, or from whom to whom. Then each separate thing it says itself, one short sentence each, with its names, "
                "figures and dates whole, and what it says is disputed, missing or not established about that very thing. Never say that "
                "it disputes nothing or that nothing is missing or not established, nor what it does not say or have: what many of my documents "
                "share is left out here. A number only as the document states it: never count what it lists, of which only parts are here. "
                "Leave out the notices that any such document has: that it is an example or "
                "a simulation, and general warnings about proof; and a note that tells its reader what to do with it (to track, record "
                "or keep things apart) is no act of the document's own. A note kept with it (a caution, that it is a summary or a copy, that "
                "something stays on the record) is the keeper's, never the words of whoever wrote or said it. Nothing of me or my life: this asks about the document, and none of the people or parties in it is me, so never call them \"you\". Say only "
                "what this document says, not what other documents say, and say a request, a claim or a question in it as a request, a "
                "claim or a question, not as a fact. Five short sentences at the most, and nothing twice.]")
# Nothing of the user, and never that nothing is disputed or missing (asked for it only where the document says so, she
# said so of four documents with a list of what is not established, against three before): held to the whole document,
# the 9B wrote "contains no disputed or missing information", "No other facts about the user's life are found", and gave
# a note to the reader ("record source IDs", "track request numbers") as what the document does (31 December, two blind readers).
# ... and when it copies out the words of others (Search.in_its_own_words), those are not given, and she is told so.
# (ACCOUNT_IS_SAID, when the document is what somebody said: Search.is_an_account.) Where an interview has "she says she saw",
# she said "she saw", and where it has "he does not recall getting it", that he did not get it. On the test puck on 1 January,
# thirteen interviews and depositions asked of three times each, two blind readers: both had 31 sentences as faulty without it
# and 18 with it; a thing said given as a fact, 17 and 4. Told only to say "does not recall", she said so of what they had
# denied. None: not told.
ACCOUNT_IS_SAID = ("[This document is what a person said, and nothing in it is shown to be so. Your first sentence says only whose account it is, when "
                   "it was given and what it is about, and nothing of what they say. Then give each thing as what that person says, the takeaway too, "
                   "with the word the document has for it in the same sentence (says, recalls, believes, denies): never as something that is so or "
                   "that happened. Say that they do not recall a thing only where they say that they do not recall it; what they say they did not do "
                   "or did not see, they say they did not do or did not see. Keep words of theirs such as \"partly\", \"about\" and \"not necessarily\".]")
SETS_OUT = ("[This document also sets out, word for word, what other records of mine say. Those parts are left out here, "
            "and are not what this document says itself. Say in a few words that it sets out other records, and not how many; never say "
            "that it does not mention, show or name other records.]")
# ... and whatever she is told, a sentence of hers that says nothing in it is disputed or missing, or that speaks of the
# other records it sets out (how many, whose, that it names none), is left out of what she says of one document. On the
# test puck on 1 January, six runs of the 98 such questions held by two blind readers to the whole document: of 13
# sentences of the first kind both readers had 12 wrong and none right, and of 78 of the second 22 wrong, and no right one
# had a point the answer was to give. Left out, 85 to 89 of the 98 answers had no wrong sentence and every point, against
# 80 to 84. A sentence with a figure or a record's number in it is kept. None: nothing is left out.
NOTHING_OF_IT = re.compile(r"\b(nothing|no (disputes?|disputed|missing|claims?|information)|not (state|say|mention) (what|that any|anything)"
                           r"|does not make any claims?|contains? no)\b[^.]{0,80}\b(disput\w*|missing|unestablished|not established)", re.IGNORECASE)
# ... in whatever words: the document is who does not, and "any" or "what is" stands before what is disputed or missing
# ("does not dispute anything or state what is missing", "nor does it contain any disputed information"). Not of a person
# ("she does not dispute any payment"), nor of a thing that is missing by name ("whether the missing names can be found").
HAS_NONE_OF_IT = re.compile(r"\b((it|this|itself|text|document|record|file|note|log|report|outline|index)( itself)?( also)? does(n't| not)|nor does (it|the \w+))"
                            r" (\w+ )?(state|say|mention|claim|contain|show|dispute|establish|assert|list|indicate|report|identify|count)\b(?! (whether|if|the truth|the authenticity)\b)"
                            r"[^.]{0,80}?\b(any|anything|what (is|was))\b[^.]{0,90}?\b(disput\w*|missing|unestablished|not established|unresolved)", re.IGNORECASE)
OF_THE_OTHERS = re.compile(r"\bother records?\b", re.IGNORECASE)
A_FIGURE_OR_RECORD = re.compile(r"\$|\b[A-Z]{2,}-?\d")
# ... and a sentence that says back what she was told of the passages ("it leaves out details shared by many of your
# documents", the test puck, 1 January): nothing of the document.
TOLD_BACK = re.compile(r"\b(left out here|leaves out (details|what|the parts)|shared by many|many of (my|your|the) (documents|records|files))\b",
                       re.IGNORECASE)
# A count that the passages she was given do not have, said of one document ("five depositions", where it sets out six
# of July and she was given five): the number is left out and the rest of the sentence said, as a count of what she has
# only part of. It is had when the passages put the number, in figures or in words, by the same things ("5 depositions",
# "depositions: 5"): a 5 anywhere is a day, a line or a page. A_COUNT: the things that are counted so; None: said as she wrote it.
A_COUNT = re.compile(r"\b(two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen"
                     r"|eighteen|nineteen|twenty|thirty|forty|fifty|\d{1,3}) (?=(depositions|records|documents|exhibits|witnesses|interviews"
                     r"|events|items|entries|requests|people|persons|participants|plaintiffs|defendants|files|emails|messages|payments)\b)",
                     re.IGNORECASE)
WORD_NUMBER = {word: n for n, word in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
                                                  "fifteen sixteen seventeen eighteen nineteen".split())} | {"twenty": 20, "thirty": 30,
                                                                                                          "forty": 40, "fifty": 50}


# Of an account (ACCOUNT_IS_SAID), a sentence of hers is held to what the person answered. Asked whether he was forced,
# a witness answers "Not as such", and she writes "He recalls being forced"; he says he did not keep a log, and she
# writes that he "does not recall keeping" one. Such a sentence mostly has a point the answer is to give as well, so it is
# said as the account has it, and left out only where nothing of it stands. HELD_TO_THE_ANSWER None: said as she wrote it.
HELD_TO_THE_ANSWER = True
ASKED_AND_DENIED = re.compile(r"\bQ: ((?:(?!\bQ:)[^?]){3,200})\?\s*(?:\d+ )?A: (?:A: )?((?:No|Not)\b(?:(?!\d+ [QA]:).){0,300})")
ASKED_AT_MOST = 4        # a question asked more often than this is the form's, not the examiner's
A_QUESTION = re.compile(r"\bQ: [^?]{3,200}\?")
NOT_RECALLED = re.compile(r"\b(?:not|n't|cannot|no longer|never)\s+(?:\w+\s+)?(?:recall|remember)s?\b", re.IGNORECASE)
NEGATED = re.compile(r"\b(not|no|never|n't|nor|none|without|den(y|ies|ied|ying))\b", re.IGNORECASE)
PLAIN_WORDS = frozenset("says said states stated recalls recall remember does that with from were have about would could their there "
                        "which being they this that them then than what when where also into only some other such these those "
                        "witness document record account deposition interview testimony asked answered believes believed".split())


def stem(word: str) -> str:
    word = word.lower()
    for ending in ("ing", "ed", "es", "s"):
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            word = word[:-len(ending)]
            break
    return word.rstrip("e")


def content_of(text: str) -> list:
    return [stem(word) for word in re.findall(r"[A-Za-z]{4,}", text) if word.lower() not in PLAIN_WORDS]


def held_to_the_answer(sentence: str, text: str):
    """What of `sentence`, said of an account whose passages are `text`, is to be said: None, as it is; or the
    account's own words where it takes a word from a question that was answered "no" and does not deny it, or says
    that somebody does not recall what the account does not say they do not recall; "" where nothing of it stands."""
    if HELD_TO_THE_ANSWER is None or re.search(r"\b(question|asked|asks|answers?)\b", sentence, re.IGNORECASE):
        return None
    words = re.findall(r"[A-Za-z']+", sentence)
    answered = set(content_of(A_QUESTION.sub(" ", text)))
    for asked in ASKED_AND_DENIED.finditer(text):
        if len(re.findall(re.escape(asked.group(1).strip()), text)) > ASKED_AT_MOST:
            continue
        of_it = set(content_of(asked.group(1))) - answered
        for at, word in enumerate(words):
            if stem(word) in of_it and not NEGATED.search(" ".join(words[:at])):
                who = words[0].lower() if words and words[0] in ("He", "She", "They") else "the witness"
                answer = re.sub(r"\s+", " ", asked.group(2)).strip()
                return f'Asked "{asked.group(1).strip()}?", {who} answered: "{answer}"'
    recalled = NOT_RECALLED.search(sentence)
    if recalled:
        wanted = set(content_of(sentence[recalled.end():])[:6])
        if not wanted:
            return None
        for said in NOT_RECALLED.finditer(text):
            if wanted & set(content_of(text[said.end():said.end() + 120])):
                return None
        best, most = "", 1
        for one in re.split(r"(?<=[.!?])\s+|\n+", text):
            one = re.sub(r"^(\d+ )?[QA]: ", "", one.strip())
            shared = len(wanted & set(content_of(one)))
            if NEGATED.search(one) and shared > most and not re.match(r"^[A-Z][\w ]{0,30}:", one):
                best, most = one, shared
        if best:
            return best
        # ... or what comes before it, where that stands by itself
        joins = list(re.finditer(r",?\s+\b(?:but|though|although|and|while|yet)\b\s+", sentence[:recalled.start()]))
        before = sentence[:joins[-1].start()].rstrip(" ,;") if joins else ""
        return before + "." if len(before.split()) >= 5 else ""
    return None


def without_counts_not_in(sentence: str, text: str) -> str:
    """`sentence` without each count of things (A_COUNT) that `text`, the passages she was given, does not put by
    the same things."""
    if A_COUNT is None:
        return sentence
    def kept(match):
        said, things = match.group(1).lower(), match.group(2).lower()
        n = int(said) if said.isdigit() else WORD_NUMBER[said]
        number = "|".join([str(n)] + [word for word, of in WORD_NUMBER.items() if of == n])
        thing = re.escape(things[:-3] if things.endswith("ies") else things.rstrip("s")[:-1] if things.endswith("sses") else things.rstrip("s"))
        have = re.search(rf"(?<![\w.,/-])({number})(?![\w]|[.,]\d)( [\w-]+){{0,2}} {thing}\w*\b|\b{thing}\w*:? ({number})(?![\w]|[.,]\d)",
                         text, re.IGNORECASE)
        return match.group(0) if have else ""
    said = A_COUNT.sub(kept, sentence)
    first = A_COUNT.match(sentence)
    return said[:1].upper() + said[1:] if first and not said.startswith(first.group(0)) else said


def says_nothing_of_it(sentence: str) -> bool:
    """Whether `sentence`, of what she says of one document, is left out (NOTHING_OF_IT)."""
    if NOTHING_OF_IT is None:
        return False
    if HAS_NONE_OF_IT.search(sentence) and not A_FIGURE_OR_RECORD.search(sentence) or TOLD_BACK.search(sentence):
        return True
    return bool(NOTHING_OF_IT.search(sentence)) or bool(OF_THE_OTHERS.search(sentence)) and not A_FIGURE_OR_RECORD.search(sentence)

# Asked for anything besides what she has said ("Anything else I should add?", "What else?", "Tell me more."),
# after she has answered something in this conversation, she is told to say only what is new, and, when
# nothing is, that there is nothing else. On the test puck of 31 December, asked so after two answers about
# one clause of a contract, she was given that clause again with nothing said of it, and gave its fault a
# third time. ONLY_WHAT_IS_NEW None: not told.
# ... but not what is said to be something else ("even if the creation is not related to the company is something else",
# the test puck, 1 January: a question of his own, answered "There's nothing else to add.")
ASKS_WHAT_ELSE = re.compile(
    r"(?<!\bis )(?<!\bare )(?<!\bwas )(?<!\bwere )(?<!\bbe )(?<!'s )(?<!\bbeen )"
    r"\b(anything|something|what|who|where|how|nothing|anyone|anybody) else\b|\b(anything|something) (more|further|besides|to add)\b"
    r"|\b(any|what) other\b|\b(tell|give|show) me (some )?more\b|^\W*((yes|okay|ok|sure|and|so)\W+)*(go on|keep going|more)\W*$", re.IGNORECASE)
ONLY_WHAT_IS_NEW = ("[I have heard your answers above, and I am asking only for what is not in them. Do not say any of it again, "
                    "not in other words either, and do not sum it up. If something that matters for what we are talking about is "
                    "left, begin with that and say nothing more. If nothing is left, your whole answer is: \"There's nothing else "
                    "to add.\"]")
# Told to go on with what she has just said (llm/said.py, tells_her_to_go_on), when the conversation is about one
# document: GOES_FURTHER passages of it, the closest to her last two answers, since what was said names nothing to
# search for; and GO_ON_NOTE. It is then no remark and nothing to think through with him, whose note has her sketch
# steps and ask which to begin with: on the Orin NX on 1 January she did so again each time he told her to begin.
# In a conversation about no document, or about several, the note alone. GOES_FURTHER 0: weighed as any question, with no note.
GOES_FURTHER = 6
GO_ON_NOTE = ("[I am telling you to go on, and I leave it to you where. Do it now: if you have proposed steps or an order, take the first of them "
              "that you have not worked through in your answers above, and tell me what there is to say of it; if not, tell me more of what you "
              "said last, with what you have not told me. Three or four sentences. Do not say the steps, the order, the summary or anything else "
              "of your answers above again, and "
              "do not ask me which to begin with.]")
# ... and where the answer before he first told her so named things one after another (named_in_order: a summary
# that says what a document covers), the code keeps the place: each time he tells her to go on she is given the
# passages closest to the next of them, and told which it is. Left to find her place she began with
# the same first step three times, or said the order again (the test puck, 1 January). Asked for more detail before any was
# taken up, she is given the best passage of each. GO_ON_TO None: GO_ON_NOTE alone.
GO_ON_TO = ("[I am telling you to go on. Of what you named, tell me now about this one: \"{thing}\". Say what my document says of it, its "
            "main points with what they mean, in three or four sentences. Begin with the thing itself, say nothing of the other things or of "
            "their order, and ask me nothing.]")
MORE_DETAIL = ("[I am asking for more detail on what you said last. Say what my document says of the two or three most important things in it: "
               "for each a fact or an explanation that you have not told me. Four sentences at the most. Propose no steps and no order, do not say the "
               "summary again, and ask me nothing.]")
# Asked to explain an idea again, further, in a different way or with other examples (llm/said.py, wants_it_explained_again), after
# an answer: the passages are given as for any question, and this in place of the notes that hold her to them. "Ideally document
# data is used factually but also to develop new ideas" (the user, 1 January): on the test puck she said the document's own picture
# three times. The note parts an idea from what happened, for "any other examples" may ask for either. None: not told.
EXPLAIN_AGAIN = ("[I have heard your answers above, and I am asking you to explain further. If it is an idea or how something works: explain it "
                 "from what you know yourself, with an example or a picture of your own from everyday life that is neither in the passages nor in "
                 "your answers above. Begin with it, work it through in three or four sentences, and do not say your earlier explanation or its "
                 "examples again. It is yours: do not say that the document gives it. What the document states stays as it states it. If instead "
                 "I ask for things that happened, or for what somebody did, paid or wrote, say only what the passages have.]")
# ... and the first time he asks for more on a section she was given whole, this: with a word of there being nothing she
# took it at once, in five conversations of six, with its licence and its pay never spoken of.
WHAT_ELSE_OF_IT = ("[I have heard your answers above, and I am asking only for what is not in them. Look through the section for a part "
                   "of it that you have not spoken of, and say what I should ask for or know about that part. One or two sentences, "
                   "and nothing that you have said, not in other words either.]")
# ... and asked what else a thing says or has in it ("Is there anything else on it?", "What else does the lease say?"), she
# is told to look for it: with the note above she said of an invoice of which she had told the due date alone
# that there was nothing else (the test puck, 31 December).
ASKS_WHAT_ELSE_IT_SAYS = re.compile(r"\b(else|more|other\w*)\b.*\b(in|on|about|says?|said|has|have|contains?|covers?|mentions?)\b", re.IGNORECASE)
WHAT_ELSE_IT_SAYS = ("[I have heard your answers above, and I am asking what else my documents say of this. Look through the passages for "
                     "what you have not told me, and say the two or three most useful things of that, and nothing that you have said. "
                     "{nothing}]")
# ... which the first time has no word of there being nothing: she took it, with the whole invoice before her and
# its due date alone told.
NOTHING_MORE_OF_IT = "Only if they have nothing more of it at all, your whole answer is: \"There's nothing else to add.\""
# ... and what she writes all the same that she has said before is not said again, and ends the answer: told so and
# asked three times more, the 9B gave two sentences word for word three times (the test puck, 31 December, one
# conversation of three). A piece is one she has said when the embedding model has it this close to one of her
# answers', or less close with this share of its words in it (Search.said_before). With nothing said, she says
# NOTHING_ELSE; and asked again right after that, she says it at once. Of the 34 pieces of those three
# conversations' what-else answers 11 come out so, every one said word for word or nearly, and none that is new;
# what sums up in other words does not.
# (Each is held to her answers' parts and to their whole sentences.)
SAID_AGAIN = (0.9, 0.75, 0.7)
NOTHING_ELSE = "There's nothing else to add."
GOES_ON_FROM_THE_LAST = re.compile(r"\W*(this|that|these|those|it|they|otherwise|because)\b", re.IGNORECASE)
SAYS_NOTHING_ELSE = re.compile(r"\bnothing (else|more|further)( left)? to add\b", re.IGNORECASE)

# Asked about a section by its title ("the intellectual property clause"), she is given all of that section and
# nothing else, when it is in at most this many passages; and again when the next thing asked is what else there is.
# On the test puck of 31 December, asked so about a contract, she had one sentence of six of that section, beside
# invoices, and the two that matter most were not among what she was given. 0: as any question.
SECTION_UP_TO = 12

# ... and with it she is told how to read a clause (a try: None, not told).
CLAUSE_NOTE = ("[This is a section of my document, word for word. Say in plain words what it means for me. {thoughts}Keep each limit it "
               "sets: say which things it covers, made when and for what, and never \"everything\" or \"every\" where it says only "
               "some. Where it asks for somebody's permission or approval, say whose, and for what. Do not give your worry as its words.]")
# ... and this in it when he asks what she thinks of it: told so always, she put a warning after every explanation.
CLAUSE_THOUGHTS = "I ask for your thoughts too: say what you would watch out for. "
ASKS_HER_THOUGHTS = re.compile(r"\b(thoughts?|think|opinion|concern\w*|worr\w+|fair|risk\w*|careful|watch out|advice|advise|should i)\b", re.IGNORECASE)
# ... and, asked what else there is, this alone: with the whole of it she told the section over again in
# place of what else he could ask for.
CLAUSE_NOTE_AFTER = ("[Of the section say only what it says: not \"everything\" or \"every idea\" where it says only some, and "
                     "whose permission it asks for.]")

# What asks what else there is on a thing it only points at ("Is there anything else on it?") is given the
# passages of the one document the last answer was read from: of an invoice she said the turnover that
# stands in the firm's account of itself (the test puck, 31 December).
WHAT_ELSE_ON_IT = re.compile(r"\b(in|on|to) (it|that|there|this)\b|\b(it|that|this) (says?|has|have|covers?|mentions?|contains?)\b"
                             r"|\bdoes (it|that|this) (say|have|cover|mention|contain)\b", re.IGNORECASE)

RECORD_BY_RECORD = ("[I am asking what my records establish. First the answer in a few words. Then what each record that "
                    "bears on it says, one short sentence each: name it by what it is, such as the agreement, the ledger or "
                    "her interview, and give its figures, dates and periods whole. Last, what they leave open or do not "
                    "have. Four sentences, five at the most, and nothing twice.]")

# What asks yes or no of something the records bear on (YES_OR_NO: "Did ...?", "Is ...?", "Was ...?", not of
# herself, of the user or whether there is something), with passages of more than one document, is told with
# them to say also what points the other way and what would settle it (OTHER_SIDE), unless it is told to take
# them record by record. She answered such a question in two sentences, "No, the documents do not show
# that", and left out what is claimed the other way and what is missing. On the case file of 29 December,
# its 20 trick questions, the 9B, two blind readers and a third where they differed: 42 of their 65 points
# before and 53 with this, complete and sound 7 and 12, eight of the eleven it is said with had more points
# and none fewer, and none less sound; the first sentence came as soon, and the answers were 71 tokens in
# the middle where they had been 53. None: not told.
YES_OR_NO = re.compile(r"^\W*(?:(?:and|so|okay|ok|well|aura)\W+)*(?:did|does|do|is|are|was|were|has|have|had)\s+"
                       r"(?!you\b|i\b|we\b|there\b)\w", re.IGNORECASE)
OTHER_SIDE = ("[Answer yes, no, or that my records do not settle it, and what that rests on. When they do not settle it, say "
              "also what in them points the other way or is claimed, and what is missing that would settle it. Three short "
              "sentences at the most.]")


# What sets two matters side by side (two_halves), with passages of more than one document, is told how it
# is answered: with nothing said of it, 18 such questions got one or two sentences each, with 45 % of
# what a right answer has (the Mac, 1 January). None: not told.
SIDE_BY_SIDE = ("[I am setting two things side by side. First say how they differ, or how they fit together, in one sentence. "
                "Then what the one is and says, and what the other is and says, each with its own figures, dates and names, and "
                "whose word it is where it is somebody's. Last, what they leave open between them. Four sentences, five at the "
                "most, and nothing twice.]")
# ... and with either, when she may say that something is not there: that a record lacks it, or that no
# other speaks of it, was said of what stood in another passage in front of her, in four of the 130
# sentences that 40 questions of several records were answered with (the Mac, 1 January). None: not told.
LOOK_BEFORE_MISSING = ("[Before you say that something is missing, that only one record speaks of it or that the others do not, "
                       "look through every passage here, and say it only when none of them has it. If one has it, say what "
                       "that one says.]")


def asks_what_they_establish(said: str, files) -> bool:
    """Whether `said` asks what the documents establish (WHAT_THEY_ESTABLISH), in words that are not
    of the name of a document it names, of `files`."""
    named = named_document(said, files) if BY_ITS_NAME else None
    return bool(WHAT_THEY_ESTABLISH.search(without_its_name(said, named) if named else said))

# What asks what a document is as a whole (THE_WHOLE_OF_IT: a summary or an overview of it, what it is
# about, its main points) is answered from the document's map, where it has one (llm/maps.py; a long
# document and a conversation, read through when it arrived): what it is about and the notes on each of its
# parts, in its order, MAP_CHARS of them at the most (`in_short` in llm/about.py), **in place of the
# passages that score best**. The Orin NX, 17 December, a minute after she had read his documents through:
# "Summarize the conversation with ..." was given seven pieces of a conversation of 1,412 messages in 35
# parts, some 45 messages, and nothing of its map, and her five sentences were of what those seven have;
# the user: "answer provided incomplete, looks like it oncly focused on the first few chats of the
# conversation". The best pieces of a long document are of whatever has the question's words, and what a
# document is about is not what any piece of it says. The document is the one the best passage is of.
#
# - With it she is not told to start broad: that is for passages (which parts and times they have, and
#   no single items), and the notes are broad already.
# - What is asked so of all the documents ("Summarize all my documents.": it finds their list first and
#   speaks of them, ALL_OF_THEM) is given the list and nothing else: it says of each what it is as a
#   whole, and the pieces that were given beside it were of one of them (that evening: the list, five
#   pieces of the conversation and one of a paper). The list found first for what asks about one
#   document is passed over: with one conversation on the device, the list says what that conversation
#   is about, and scores 0.75 for "Summarize my conversation with ...".
# - "Tell me about ..." and "What do you know about ..." are for the whole only when what they find
#   first is what is written about a document (TELLS_OF_IT): "Tell me about the plumber." is not.
# - MAP_CHARS: the notes of that conversation are 14,163 characters and the window was of 4,096 tokens, of
#   which her instructions are 750, the conversation so far up to 760 and her answer 150 (8,192 since
#   28 December, and MAP_CHARS is as it was). 0: never.
THE_WHOLE_OF_IT = re.compile(OVERVIEW.pattern + r"|\bwhat\b[^.?!]*\babout( (in|during|over|last|this)\b[^.?!]{0,40})?\W*$"
                             r"|\b(main|key) (points|topics|matters|events|things)\b|\bhighlights\b|\bgist\b", re.IGNORECASE)
ALL_OF_THEM = re.compile(r"\b(documents|files|papers|everything|all of (it|them))\b", re.IGNORECASE)
TELLS_OF_IT = re.compile(r"\b(tell|know|say)\b[^.?!]*\babout\b", re.IGNORECASE)
WHICH_THERE_ARE = re.compile(r"\b(which|what|how many)\b[^.?!]{0,20}\b(documents|files|papers)\b[^.?!]{0,12}\b(have|are|did)\b",
                             re.IGNORECASE)
# What asks of all the documents and names nothing else is made of these words and "documents" (or
# "files", "papers"): it is given their list whatever else was found. "Summarize what my documents
# say about the roof." names the roof, and is given what was found.
# ... and of the words that say when or where they are to be had: on the Orin NX on 21 December "Well,
# tell me what documents I have available for me today." was given passages of a conversation for
# "available" and "today", and answered that it was not found.
THE_ASKINGS_OWN = frozenset("""
    a an the of my our all every each both me you i we us can could would will please give tell show summarize
    summarise summary overview recap rundown sum up go over through walk run what which how many is are do does did
    have has got in on at about and so now then well okay just let's short brief briefly quick quickly this that
    these those device here it them uploaded sent gave given there whole everything for to with by documents
    document files file papers available today currently current right moment loaded stored saved kept access
    any list send upload uploads see view hold holds been hey hi""".split())
# ... and what asks what is on the device without a word for the documents: on the Mac with the Orin NX's
# index on 22 December "What's on the device?", "What do you have access to?" and "What have I uploaded?"
# were not given the list, and answered that she cannot see the device or with one document of four.
ON_THE_DEVICE = re.compile(r"\bwhat(?:'s| is| do you have| have you got)? (?:on|in) (?:the|this|my) (?:device|puck)\b"
                           r"|\bwhat (?:do|can) you (?:have access to|see|hold|have on (?:here|there|it))\b"
                           r"|\bwhat (?:have|did) i (?:upload\w*|sen[dt]|give|given|gave)(?: (?:you|to you|here|in))?\W*$"
                           r"|\bwhat do i have (?:uploaded|loaded|saved|stored|on (?:here|it|the device))\b"
                           r"|^\W*what(?:'s| is) (?:uploaded|loaded|stored|saved)\b", re.IGNORECASE)


def names_only_the_documents(said: str) -> bool:
    """Whether `said` speaks of the documents and of nothing else, by its words alone."""
    words = re.findall(r"[a-z']+", said.lower())
    return bool({"documents", "files", "papers"} & set(words)) and all(word in THE_ASKINGS_OWN for word in words)


MAP_CHARS = 6000
# ... and what asks her to judge a document as a whole (JUDGES: her opinion of it, what is weakest,
# strongest or missing in it, its risks, what would make it fail, whether to invest by it), when it names
# the document by its file's name or as "this paper", "the guide", "my expenses" (ONE_OF_THEM): on the Mac
# with the Orin NX's index on 22 December, of seventy such things asked of his four documents, 39 were
# right; "What would you improve in the white paper?" was asked without the passages first and answered
# with "the second section" of a paper she had not read, and "What are the risks in the white paper?"
# with what three pieces of it said. It is given the whole of a short one and the map of a long one, as
# what asks for a summary. None: as until then.
JUDGES = re.compile(r"\b(opinions?|think of|weak\w*|strong\w*|missing|lack\w*|improve\w*|fix|risks?|risky|worr\w*|"
                    r"fail\w*|go wrong|sound|convinc\w*|invest|skeptic\w*|critic\w*|critique|flaws?|problems?|"
                    r"confusing|unclear|fun|odd|strange|learn\w*|shorter|honest\w*|verdict|pitch|"
                    r"strategy|best way|fair|unfair|reasonable|makes? sense|good (?:idea|deal)|balanced|realistic|"
                    r"believable|credible)\b", re.IGNORECASE)
# ... and so is what goes on from such a thing, or from what was asked of a document, and judges or asks
# what she would do without naming a document of its own ("What would a regulator worry about here?",
# "How should I budget the next quarter based on this?", "What would you cut first?"): it is given the
# document the conversation is about (the thread's subject), when it points back or is short.
GOES_ON_JUDGING = re.compile(r"\bwhat would you\b", re.IGNORECASE)
POINTS_AT_IT = re.compile(r"\b(this|that|these|those|it|its|them|they|their|here|there)\b", re.IGNORECASE)
JUDGES_SHORT = 6
# ... and she is told to judge it from what she is given: given the paper's map, "Is there anything
# worrying in the white paper?" was answered that nothing was, "What is missing from my messages?" that it
# was not found, and "What are the risks in the white paper?" with its disclaimers. None: no such note.
JUDGE_NOTE = ("[That is all I have of {file}, whole or part by part. Judge it from that, as yourself: say what it is about, "
              "in its own names, plans and figures, and what you make of them. A risk, a gap, a weakness or what is "
              "worrying is your own reading of what is there: never say that it was not found or that there is none.]")
ONE_OF_THEM = re.compile(r"\b(this|that|the|these|those) (paper|white ?paper|guide|document|file|report|spreadsheet|workbook|"
                         r"sheet|invoices?|chat|conversation|messages|game|numbers|plan)\b"
                         r"|\bmy (expenses|spending|invoices?|purchases|messages|chat|conversation)\b", re.IGNORECASE)
# ... and the document is the one it names by its file's name, when it names one and only one so: on the
# Orin NX on 21 December "summarize the white paper for me" found a conversation of his first (0.68), was
# given that conversation's map, and was answered that it was not found, with a file named "... Investor
# Whitepaper ..." on the device. A word of a name counts when the question has it, or has it as two words
# ("white paper"), and is not one of the asking's own words, a file's type or a word any file may be
# called; the document whose name has most of the question's words is the one, and a tie names none.
# False: the best passage's, as until then.
BY_ITS_NAME = True
# ... and when that document stands in a folder with others, the best passage of each of those comes after its
# own: on the car's directory (27 December) "What have I spent on the car, receipt by receipt?", "Which fluids
# does the car need, and how much of each?" and "What is due next on the car, and when?" named
# "Kestrel/about_the_car.md", were given its one passage, and were answered that nothing was found, with the
# receipts and notes in the folder. False: its own passages alone.
NAMED_IN_A_FOLDER = True
# ... and when it names two documents or more by their files' names, so that neither is the one, the best
# passage of each is given beside what was found: on the client folders (27 December) "Does the grant budget
# add up to what the application asks for?" was given the application and not the budget, and was answered
# that the budget was not to be seen, and once that it matched. At most this many; None: not so.
BY_NAME_EACH = 3
# A number that ties documents together and nothing else does: a matter number in an engagement letter and
# on its invoices, an invoice number on the invoice and in the payments log. On the client folders (27
# December) "Has Moorgate Bakery paid everything I've invoiced them?" was given the letter, which has the
# matter number, and none of the invoices, which have nothing else of the client, and "What is invoice
# INV-1201 for, and which client is it?" was answered that the client was not found. Letters, then a dash,
# then digits. The documents that have one the question or a passage it was given has bring their first
# passage that has it, and those then bring theirs: LINK_HOPS steps, LINKED passages at the most; None: not so.
IDENTIFIER = re.compile(r"\b[A-Z]{1,6}-\d{2,}(?:-\d+)*\b")
LINK_HOPS = 2
LINKED = 4
# A folder named by the whole of its name, of two words or more ("Harrow and Finch", "Moorgate Bakery"; one
# word, "Money", "Engine", is said of too much else), brings the best passage of each document under it, at
# any depth, that was not given: on the client folders (27 December) "Summarize where things stand with
# Harrow and Finch." and "What am I doing for Moorgate Bakery?" were given the client's letter and notes and
# nothing of the matter's folder under them. At most this many; None: not so.
IN_THE_NAMED_FOLDER = 4
NOT_A_NAME = frozenset("pdf docx doc xlsx xls csv html htm txt md copy final draft new version scan scanned".split())


def as_said(name: str) -> str:
    """A folder's name, or what is said, as it is said: "Harrow_&_Finch" and "harrow-and-finch" are
    "harrow and finch"."""
    return " ".join(re.sub(r"[_\-]+", " ", name.replace("&", " and ")).lower().split())


# What asks what a document he names is, or comes to (WHAT_IT_COMES_TO: its subject, its purpose, its main
# point, what to take away from it), is given the document's first passages, OPENS_WITH of them, before the
# others, and as many fewer of the document's passages that score lowest, so that it is no more to read. A
# document says what it is where it begins, and the passages that score best are of whatever has the
# question's words: of a long file of a case those are what it quotes of other records. Of the 280 facts of
# their own that the documents of the case's 100 direct questions have, 241 were given without this, 245
# with two of the first passages, 266 with three and 268 with four; ten questions had none of them for no
# other reason. Not when it is given the document's map or the whole of it. 0: never.
WHAT_IT_COMES_TO = re.compile(r"\bsubject(?: matter)?(?= (?:of|and)\b)|\btake-?aways?\b|\b(?:purpose|point|gist|thrust) of\b|\bbottom line\b"
                              r"|\b(?:main|key|principal|central|overall|chief) (?:points?|ideas?|arguments?|messages?|claims?|"
                              r"findings?|conclusions?|subject|purpose)\b|\bwhat (?:kind|sort|type) of (?:document|file|paper)\b",
                              re.IGNORECASE)
OPENS_WITH = 4


def its_own(said: str, files: list) -> list:
    """The files of the one document of `files` that `said` names (named_document): that file, or the files
    of one name that differ in their ending alone (a ledger as a PDF and as a workbook); [] for none."""
    one = named_document(said, files)
    if one:
        return [one]
    named, _ = documents_named(said, files)
    most = max(named.values(), default=0)
    best = [file for file, count in named.items() if most and count == most]
    return best if len({re.sub(r"\.[^./]*$", "", file) for file in best}) == 1 else []


def named_document(said: str, files: list) -> Optional[str]:
    """The one of `files` that `said` names by the words of its name, or None. A word after "the",
    "this", "that" or "my" that ends one of the name's ("the paper" of "Whitepaper") names it too; of
    two named alike, the one named by such a word ("Does the guide mention ...?") is the one, which is
    how a document is spoken of, and a name in the question is what is asked about it."""
    named, by_pointing = documents_named(said, files)
    most = max(named.values(), default=0)
    best = [file for file, count in named.items() if count == most]
    if most and len(best) > 1 and sum(by_pointing[file] for file in best) == 1:
        best = [file for file in best if by_pointing[file]]
    return best[0] if most and len(best) == 1 else None


def documents_named(said: str, files: list) -> tuple[dict, dict]:
    """Each of `files` that `said` names by a word of its name, with how many words, and whether one of
    them follows "the", "this", "that" or "my" (named_document says which words name it)."""
    def words_of(text):
        return [word[:-1] if len(word) > 3 and word.endswith("s") else word for word in re.findall(r"[a-z]+", text.lower())]
    said_words = words_of(said)
    asked = set(said_words) | {first + second for first, second in zip(said_words, said_words[1:])}
    pointed = {word for before, word in zip(said_words, said_words[1:]) if before in ("the", "this", "that", "my")} \
        | {word + after for before, word, after in zip(said_words, said_words[1:], said_words[2:])
           if before in ("the", "this", "that", "my")}
    named, by_pointing = {}, {}
    for file in files:
        name = {word for word in words_of(re.sub(r"\.[^.]*$", "", file.rsplit("/", 1)[-1]))
                if len(word) >= 3 and word not in THE_ASKINGS_OWN and word not in NOT_A_NAME}
        has = name & asked | {word for word in pointed - name if len(word) >= 5 and word not in THE_ASKINGS_OWN
                              and word not in NOT_A_NAME and any(part.endswith(word) and len(part) >= len(word) + 3 for part in name)}
        if has:
            named[file] = len(has)
            by_pointing[file] = bool(has & pointed)
    return named, by_pointing


def shown_as(files: list) -> dict:
    """What she is told each of `files` is called, of those filed in a folder ("Business/lease.pdf"):
    its file's own name, or all of it when another document has that name too, so the two can be told
    apart. Folders are his way of choosing what a summary report is of; a document is the same one
    wherever it is filed."""
    own: dict = {}
    for file in files:
        own.setdefault(file.rsplit("/", 1)[-1], []).append(file)
    return {file: file.rsplit("/", 1)[-1] for file in files if "/" in file and len(own[file.rsplit("/", 1)[-1]]) == 1}


def as_shown(messages: list, shown: dict) -> list:
    """`messages` with each document filed in a folder called as she is told it is (`shown_as`)."""
    if not shown:
        return messages
    called = re.compile("|".join(re.escape(file) for file in sorted(shown, key=len, reverse=True)))
    return [{**message, "content": called.sub(lambda found: shown[found.group()], message["content"])}
            if isinstance(message.get("content"), str) else message for message in messages]


def without_its_name(said: str, file: str) -> str:
    """`said` without the words, and the two words written as one, that are of `file`'s name: "who the
    CEO is from the white paper" of "Investor Whitepaper v08.pdf" is "who the CEO is from the", which
    its own words are looked up by in that document (the paper's name is in many of its paragraphs)."""
    def stem(word):
        return word[:-1] if len(word) > 3 and word.endswith("s") else word
    name = {stem(word) for word in re.findall(r"[a-z]+", re.sub(r"\.[^.]*$", "", file.rsplit("/", 1)[-1]).lower()) if len(word) >= 3}
    words = re.findall(r"[A-Za-z0-9']+", said)
    kept, at = [], 0
    while at < len(words):
        if at + 1 < len(words) and stem((words[at] + words[at + 1]).lower()) in name:
            at += 2
        elif stem(words[at].lower()) in name:
            at += 1
        else:
            kept.append(words[at])
            at += 1
    return " ".join(kept)


NOT_OF_THAT_TIME = ('[Not one of these passages names {time}. So do not answer "I did not find it": say that you have '
                    'nothing for {time}, and say which times these passages are for.]')


# ... and when the month is named and its year is not: a sheet "December-January", asked about in December
# 2026. The 4B then said that December 2026 "is not included", that there is no "separate breakdown" for it,
# and "I did not find it in your documents", with the sheet before it. None: not told.
THAT_MONTH_WITHOUT_ITS_YEAR = ("[These passages have a part named for {month}, with no year, perhaps together with another "
                               "month. That part is the one I mean by this month: do not answer that you did not find it "
                               "or that it is not included. Give me what that part has, and say how it is named.]")


def _names(have: str, month: str, year: str):
    """Whether the text `have` names the month (its name, or its first three letters) or, with no month,
    the year (its number, or its last two figures in a date)."""
    if month:
        return re.search(rf"\b({month}|{month[:3]})\b", have, re.IGNORECASE)
    return re.search(rf"(?<!\d){year}(?!\d)|\d{{1,2}}[/.-]\d{{1,2}}[/.-]{year[2:]}(?!\d)|'{year[2:]}(?!\d)", have)


def _months_and_years(said: str):
    """(the time's name, its month or "", its year) for each month and year `said` asks about from today."""
    for name in _times_named(said):
        *month, year = name.split()
        if len(month) <= 1:     # not a day: "Tuesday 15 December 2026"
            yield name, (month[0] if month else ""), year


def not_of_that_time(said: str, found: list[Found]) -> str:
    """NOT_OF_THAT_TIME for the first month or year `said` asks about from today that nothing in
    `found` names; "" when each is named, when no such time is asked about, or when nothing was found."""
    if NOT_OF_THAT_TIME is None or not found:
        return ""
    have = " ".join(f"{passage.heading} {passage.text}" for passage in found)
    for name, month, year in _months_and_years(said):
        if not _names(have, month, year):
            return NOT_OF_THAT_TIME.format(time=name)
    return ""


def that_month_without_its_year(said: str, found: list[Found]) -> str:
    """THAT_MONTH_WITHOUT_ITS_YEAR for the first month `said` asks about from today that `found` names
    while nothing in it names the year; "" otherwise."""
    if THAT_MONTH_WITHOUT_ITS_YEAR is None or not found:
        return ""
    have = " ".join(f"{passage.heading} {passage.text}" for passage in found)
    for name, month, year in _months_and_years(said):
        if month and _names(have, month, year) and not _names(have, "", year):
            return THAT_MONTH_WITHOUT_ITS_YEAR.format(month=month)
    return ""


def _now() -> str:
    """The date and time as the model is told them, in the words it should
    say them in: "Today is Thursday 10 December 2026. The time is 3:42 PM." """
    now = _local()
    return (f"Today is {time.strftime('%A', now)} {now.tm_mday} {time.strftime('%B %Y', now)}. "
            f"The time is {now.tm_hour % 12 or 12}:{now.tm_min:02d} {'AM' if now.tm_hour < 12 else 'PM'}.")


def as_the_documents_write(question: str, named: list) -> str:
    """`question` with each name that was heard a sound off written as the documents write it,
    where one thing was near it; one that two are near stays as it was heard."""
    heard: dict = {}
    for one in named:
        if one.heard:
            heard.setdefault(one.said, []).append(one.name)
    for said, names in heard.items():
        if len(names) == 1:
            question = question.replace(said, names[0])
    return question


def without_the_names(text: str, named: list) -> str:
    """`text` without the names that `named` (what a question names, ingest/named.py) were asked
    by: what is asked of each side, said of neither. `text` itself when nothing else is left."""
    left = text
    for name in sorted({name for one in named for name in (one.said, one.name)}, key=len, reverse=True):
        left = re.sub(rf"\b{re.escape(name)}(?:['’]s)?(?!\w)", " ", left)
    left = re.sub(r"\s+", " ", left).strip()
    return left if re.search(r"\w{3}", left) else text


def asked_back_for(said: str) -> str:
    """What a question that asks for an earlier conversation asks for, as it is searched for: the
    question without its asking words and the time it names; "" when nothing is left that names
    anything ("What did we talk about last time?")."""
    left = A_TIME_BEFORE.sub(" ", ASKS_BACK.sub(" ", said))
    left = re.sub(r" ([?.!,])", r"\1", " ".join(NOT_WHAT_IS_ASKED_FOR.sub("", left.strip()).split()))
    return left if re.search(r"\w{3}", left) else ""


def as_said_then(exchange: Exchange) -> str:
    """An exchange of an earlier conversation as the model is given it: with the day it was said;
    with her answer, cut to RECALL_CHARS, and with a word that it was of the documents as they
    were then when it was given passages of them (they are read again)."""
    then, today = time.strptime(exchange.at[:10], "%Y-%m-%d"), _local()
    day = "Earlier today" if then[:3] == today[:3] else "On " + time.strftime("%A %d %B %Y", then).replace(" 0", " ")
    answered = exchange.answered if len(exchange.answered) <= RECALL_CHARS else exchange.answered[:RECALL_CHARS].rstrip() + " ..."
    return (EARLIER_READ if exchange.given else EARLIER_APART).format(day=day, said=exchange.said, answered=answered)


def heard_wrongly(named: list) -> str:
    """What she is told of the names in `named` that were heard a sound off (HEARD_AS,
    HEARD_ONE_OF), a line each; "" when none was."""
    heard: dict = {}
    for one in named:
        if one.heard:
            heard.setdefault(one.said, []).append(one.name)
    return "\n".join(HEARD_AS.format(heard=said, name=names[0]) if len(names) == 1
                     else HEARD_ONE_OF.format(heard=said, names=" and ".join(f'"{name}"' for name in names))
                     for said, names in heard.items())


def only_spaced(heard: str, written: str) -> bool:
    """Whether `heard` and `written` are the same letters, spaced, joined or cased otherwise ("white
    paper", "Whitepaper"): nothing was heard wrongly, and she is not told it may have been. Told so,
    asked to summarize the white paper she said twice in seven that she had only its headings and
    could not, where asked it as "Whitepaper" she summed it up (the Mac, 26 December)."""
    def letters(said: str) -> str:
        return re.sub(r"[\W_]", "", said).lower()
    return bool(letters(heard)) and letters(heard) == letters(written)


def rewritten(heard: str, written: str) -> list[tuple[str, str]]:
    """What of `heard` was written otherwise in `written` (AS_WRITTEN): (as heard, as written) for each
    run of words that differs."""
    one, other = heard.split(), written.split()
    return [(" ".join(one[i1:i2]).strip(".,?!"), " ".join(other[j1:j2]).strip(".,?!"))
            for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=one, b=other, autojunk=False).get_opcodes()
            if tag != "equal" and i2 > i1 and j2 > j1]


# A sentence written for one document is not written again for another: the same disclaimer, caption or
# checklist in every file of a case was 27% of what she read for a question of it, and 42% of what she
# read was such sentences (the case file of 29 December). Only sentences longer than SAID_ONCE_FROM
# characters, so a "Yes." or a date in two documents stays in both. None: each written wherever it stands.
SAID_ONCE_FROM = 40


def _as_passages(found: list[Found], common: Optional[Callable[[str], bool]] = None) -> str:
    """What the search found, as the model is given it; "" for nothing.

    What stands under one heading of one file is written once, where the
    best passage of it was found, with its sentences in the document's
    order and each of them once. Until 14 December every passage was written
    as it was found, one after the other. Of a long section the model then
    read the same sentence several times and the paragraphs out of order: a
    long paragraph is cut in pieces, each beginning with the paragraph's
    first sentence, and several pieces of one are found for one question.
    Asked for the four founders a paper names, each in a paragraph of his
    own, it had all four paragraphs among eight passages and named three;
    with the same sentences written as they stand in the paper, the four
    (CLAUDE.md, "Written as it stands in the document"). A sentence left out
    between two of a paragraph is marked " ... ". A passage that does not
    say where it stands is written whole, before the others of its heading.
    A sentence `common` says many documents have is left out (Search.is_common).
    """
    if not found:
        return ""
    under: dict = {}                    # (file, heading) -> the passages found of it, in the order found
    for passage in found:
        under.setdefault((passage.file, passage.heading), []).append(passage)
    written = ["[Found in my documents for this:]"]
    said: set = set()
    for (file, heading), passages in under.items():
        lines = [f"From {file}, {heading}:" if heading else f"From {file}:"]
        lines += [passage.text for passage in passages if not passage.parts]
        sentences = where.each_once([sentence for passage in passages for sentence in where.sentences(passage)])
        if common:
            sentences = [one for one in sentences if not common(one.text)]
        if SAID_ONCE_FROM is not None:
            new = [one for one in sentences if len(one.text) <= SAID_ONCE_FROM or " ".join(one.text.split()) not in said]
            said.update(" ".join(one.text.split()) for one in sentences if len(one.text) > SAID_ONCE_FROM)
            sentences = new
        before = None
        for sentence in sorted(sentences, key=lambda one: (one.page or 0, one.paragraph, one.sentence)):
            if before is not None and (sentence.page, sentence.paragraph) == (before.page, before.paragraph):
                follows = sentence.sentence == before.sentence + 1 or before.text.endswith("...")
                lines[-1] += (" " if follows else " ... ") + sentence.text
            else:
                lines.append(sentence.text)
            before = sentence
        written.append("\n".join(lines))
    return "\n\n".join(written)


def you_are(prompt: str, passages: list, name: Optional[str]) -> str:
    """YOU_ARE of `passages`, where `prompt` asks after the user's own (MINE) and his `name` is known:
    his whole name and his first name, as each stands in them by itself; or "" when neither does."""
    if YOU_ARE is None or not name or not MINE.search(prompt):
        return ""
    text = "\n".join(passage.text for passage in passages)
    words = name.split()
    written = [name] if re.search(rf"\b{re.escape(name)}\b", text) else []
    if len(words) > 1 and re.search(rf"\b{re.escape(words[0])}\b(?!\s+{re.escape(words[1])}\b)", text):
        written.append(words[0])
    return YOU_ARE.format(names=" or ".join(f'"{one}"' for one in written)) if written else ""


def _build_messages(passages: str, turn_history: list, prompt: str, of_himself: str = "", again: str = "",
                    thinks: bool = False, first_without: bool = False) -> list:
    """The chat messages for one reply. `passages` is the text found in the
    user's documents, or "" when nothing was found; `of_himself` is what the
    user told her of himself that bears on a question about himself, or "".

    The system message is the instructions, then the day and, when the app
    has their name, who the user is. The time, and then the limits the user
    has told her of that what he says touches, when there are any
    (llm/told.py), stand in brackets at the head of the last message, after
    the turns: what stands before them is the same from one question to the
    next, and is read once (KEEP_THE_CONVERSATION). The day is not there:
    next to the question, "What time does the train to Edinburgh leave?" was
    answered that the only train was in October, "not for today" (three runs
    of three, 28 December). What the search found goes in the last
    message, with what the user said; the "qwen" chat
    format the model is loaded with drops every system message but the first.
    The order within that message was measured on the example documents:

    - Passages come after the question. Reading them with the question in
      mind, the model picked the right entry of a dated list and gave every
      part of an answer; with the passages first, or in the system message,
      it often did not.
    - After the passages the question is said once more (QUESTION_AGAIN).
      Without that the 1.5B model, at the end of several hundred words of
      passages, answered what the turns before had been about: of 190
      household questions asked one after another it gave 27 the answer to
      an earlier one, word for word ("Who is the plumber?" got what had to
      be done before the trip to Lisbon), and 119 came out as expected. With
      it, none and 160. The 7B model did not repeat itself; of the 190 it
      got 175 right as it was, and 179 with this and the rule of `find`.
    - The note that nothing was found comes before the question. In the
      system message it was not heeded in follow-up questions, and the model
      made the fact up; after the question it was all the model answered to,
      general knowledge included. It comes with what asks for something
      (NOTE_FOR), and not with a remark.
    - What he told her of himself comes as the passages do, after the
      question and before them, and the question is said again after it.
    - What asks her to think something new with him (`thinks`, THINKS_WITH)
      has THINKS_NOTE in place of the note, and THINKS_AID after the passages.
    """
    day, _, clock = _now().partition(" The time is ")
    name = state.active_user_name
    if name:
        day = f"{day} {USER.format(name=name)}"
    limits = "" if ends_the_conversation(prompt) or only_thanks(prompt) else told.limits_text(prompt)
    given = "\n\n".join(part for part in (of_himself, passages, THINKS_AID if thinks and passages else "") if part)
    said = (f"{prompt}\n\n{given}\n\n{QUESTION_AGAIN.format(question=again or with_its_times_named(prompt))}" if given
            else f"{AN_ENDING}\n\n{prompt}" if AN_ENDING and ends_the_conversation(prompt)
            else f"{ONLY_THANKS}\n\n{prompt}" if ONLY_THANKS and only_thanks(prompt)
            else f"{prompt}\n\n{GO_ON_NOTE}" if GOES_FURTHER and turn_history and tells_her_to_go_on(prompt)
            else (f"{prompt}\n\n{THINKS_NOTE}" if THINKS_NOTE_AFTER else f"{THINKS_NOTE}\n\n{prompt}") if thinks and THINKS_NOTE
            else f"{NOT_READ_YET or NO_PASSAGES}\n\n{prompt}" if first_without and NO_PASSAGES and (NOTE_FOR is None
                                                                                         or re.search(NOTE_FOR, prompt, re.IGNORECASE)
                                                                                         and not (TELLS and TELLS.match(prompt)))
            else f"{NO_PASSAGES}\n\n{prompt}" if NO_PASSAGES and (NOTE_FOR is None or re.search(NOTE_FOR, prompt, re.IGNORECASE)
                                                             and not (TELLS and TELLS.match(prompt)))
            else prompt)
    head = "\n\n".join(part for part in (clock and f"The time is {clock}", limits) if part)
    return [{"role": "system", "content": f"{INSTRUCTIONS}\n\n{day}"}, *turn_history,
            {"role": "user", "content": f"({head})\n\n{said}" if head else said}]


def _name_the_sequence(llm) -> None:
    """Have llama-cpp-python name sequence 0 when it clears llama.cpp's memory.

    Before reading a prompt llama-cpp-python removes from llama.cpp's memory
    everything after the part it keeps, and asks for that with sequence -1,
    "every sequence". The llama.cpp inside NVIDIA's Jetson build of
    llama-cpp-python 0.3.14 takes -1 for a mistake and stops the whole process
    (GGML_ASSERT in llama-kv-cache-unified.cpp), which on the board killed the
    app at the end of every boot. llama-cpp-python only ever uses sequence 0,
    so naming it removes the same, and PyPI's build takes either.
    """
    remove = llm._ctx.kv_cache_seq_rm
    llm._ctx.kv_cache_seq_rm = lambda seq_id, p0, p1: remove(max(seq_id, 0), p0, p1)


def _its_own_chat(llm):
    """Have the model given its chat as its own file says, with the thinking
    switched off (NOT_THINKING). Gives what makes a chat into the prompt, or
    None for a file that has no template: its chat is then given as the
    model was loaded to be given it."""
    template = (getattr(llm, "metadata", None) or {}).get("tokenizer.chat_template")
    if not template:
        return None
    from llama_cpp import llama_chat_format

    def text(token: int) -> str:
        return llm._model.token_get_text(token) if token >= 0 else ""

    formatter = llama_chat_format.Jinja2ChatFormatter(template=template, eos_token=text(llm.token_eos()),
                                                      bos_token=text(llm.token_bos()), stop_token_ids=[llm.token_eos()])
    formatter._environment.globals.update(NOT_THINKING)
    llm.chat_handler = formatter.to_chat_handler()
    return formatter


def _wait_for_each_batch(llm, synchronize) -> None:
    """Have llama-cpp-python wait for the GPU after every batch of a prompt.

    llama-cpp-python gives llama.cpp a prompt 512 tokens at a time and waits
    for the GPU only when it takes a word of the reply. In the same Jetson
    build llama.cpp starts on a batch while the GPU is still working on the
    one before, and what the model remembers of the prompt is spoilt. On the
    board the replies were then the letter G, 150 times, and nothing was
    spoken: in the app from the first question, and in a script of 36
    questions from the fourth to the last. The instructions and the date are
    over 512 tokens, so every prompt read from its start is of two batches.

    `synchronize` is llama_cpp.llama_synchronize, which returns when the GPU
    is done. It costs nothing: the reply waits for the same work. This holds
    while a batch is one piece of work for llama.cpp, which it is at
    llama-cpp-python's batch size (n_batch 512, llama.cpp's n_ubatch); a
    larger n_batch brings the fault back inside llama.cpp, out of reach.
    """
    decode = llm._ctx.decode

    def decode_and_wait(batch):
        decode(batch)
        synchronize(llm._ctx.ctx)

    llm._ctx.decode = decode_and_wait


class LLMEngine:
    """The model, and the prompt it is given for each question."""

    def __init__(self) -> None:
        self._llm = None
        self._loaded = False
        self._search: Optional[Search] = None
        # How the last reply went, for whoever measures the wait (tools/simulate): "search_s", then
        # from the moment the reply was asked for "first_token_s" (the search and the prompt being
        # read), "prompt_tokens", and "tokens" written in "written_s". Empty until a reply has begun.
        # When she was asked without the passages first (SURE_FROM): "first_without", which is
        # "answered" or "did not know", and for the second how long that took, "first_without_s",
        # which is part of "first_token_s".
        self.timing: dict = {}
        self.of_himself = self.of_his_limits = 0
        # how many exchanges of earlier conversations the last question was given, for the simulation's report
        self.of_earlier = 0
        # Why the search was not sure of what it last found, or "" when it was (`find`); and the
        # passages the model was given for the last reply, once that was settled (`_gives`).
        self.not_sure = ""
        self._gone_through: set = set() # the passages her answers rested on when she was told to go on (_further)
        self.thinks_with = False        # ... and whether that is because it asks her to think with him (THINKS_WITH)
        self.asks_advice = False        # whether what was last said asks for advice, or goes on from it (ADVISES)
        self.as_heard: list = []        # what of the last question was heard a sound off, and how the documents write it (AS_WRITTEN)
        self.as_written = ""            # ... and the question so written
        self._conversation: list = []   # what this conversation has already said, for a word heard one letter off
        self.of_the_subject = ""        # the document what was last said goes on about (FOLLOWS_THE_DOCUMENT), or ""
        self.judging = ""               # the document what was last said asks her to judge (JUDGES), or ""
        self.gave: list = []
        # the things of the documents that the question being answered names (ingest/named.py)
        self.named: list = []
        # What was said in this conversation and answered from the documents (`_not_shown`).
        self._read_for: list = []
        # What this conversation is about (FOLLOWS_THE_SUBJECT).
        self._thread = Thread()
        self._section: Optional[tuple] = None   # (file, heading, what was asked) of the section the last answer was given (SECTION_UP_TO)
        # What was asked and answered in the conversation that is going on, to be put away when it
        # has ended (RECALLED); and whether exchanges that were put away wait for their vectors.
        self._talk: list[Exchange] = []
        self._talk_lock = threading.Lock()
        self._talk_waits = False
        # How many prompts of a caller's own have been read (chat_direct): the instructions are
        # read again after the last of them.
        self._direct = 0
        self._direct_lock = threading.Lock()
        # What makes a chat into the model's prompt, when the file has a template of its own
        # (_its_own_chat); and the state the model is in after her instructions, with the tokens
        # it had read by then: (tokens, state, bytes), or None when it is not kept
        # (KEEP_THE_INSTRUCTIONS).
        self._formatter = None
        self._kept = None
        # The state after the conversation so far, as _kept (KEEP_THE_CONVERSATION), or None.
        self._turns = None

    @property
    def loaded(self) -> bool:
        return self._loaded

    def load_search(self) -> None:
        """Load the search in the user's documents: the embedding model, on
        the CPU. Part of load()."""
        if self._search is None:
            t0 = time.monotonic()
            self._search = Search(DATA_DIR)
            # ... and the documents are read now, so that the first question does not wait for it
            self._search.ready()
            print(f"[llm_engine] Document search loaded in {time.monotonic()-t0:.1f}s")

    def find(self, question: str, earlier: list[str]) -> list[Found]:
        """The passages of the user's documents the model is given for
        `question`, which the user asked after the questions in `earlier`.

        The question is searched for on its own first. "What is his
        number?" finds nothing useful that way: searched for together with
        the questions before it, it does, and the best two of that search
        are given after the question's own.

        After them, and not in their place. Until 12 December they took the
        fifth and the sixth place, and a question whose answer was in its
        own fifth or sixth passage lost it whenever the questions before it
        happened to score as well with it as it did alone: 6 of 168
        household questions asked one after another, and with the passage
        the answer (5 or 6 of the answers each of three models lost in a
        row). Now all 168 keep theirs, with 4.9 passages each where they had
        4.4, and a follow-up of the conversations has 6.6 where it had 5.4.

        Not when the question is about something new. Then it scores
        higher on its own than with the questions before it (0.74 against
        0.68 in the middle, for 168 household questions each asked after
        four that have nothing to do with it), and what the other search
        finds is about those: it gets the passages it would get at the
        start of a conversation. For the 23 follow-ups of the household
        conversations the search with the earlier questions scored higher
        every time, by 0.12 in the middle and by 0.005 at the least, so it
        is left out only when it scores more than FOLLOW_UP_WITHIN lower.

        A follow-up that says little by itself is searched for as the
        conversation (FOLLOW_UP_LEADS), one that asks for all of something
        is told how the other paragraphs of what was found begin
        (ASKS_FOR_ALL), and a question about something else, which finds
        nothing of its own or asks about the documents as a whole, gets
        nothing of the conversation's (POINTS_BACK); the top of this file
        says when, and why.

        What was found for something that is not close to any passage, and
        has none of the documents' words or is a remark ("Thank you."), is
        the nearest there is and no more, and is not given (WEAK_UNDER).
        """
        self.judging = ""
        # What it names of the documents; a name heard a sound off is searched for as they write it.
        # What it names of the documents; a name heard a sound off is searched for as they write it.
        self.as_heard = []
        if AS_WRITTEN and hasattr(self._search, "as_written"):
            written = self._search.as_written(question, self._conversation or earlier)
            self.as_heard = rewritten(question, written)
            self.as_written = written
            if written != question:     # (a count: what was said is the user's own)
                print(f"[llm_engine] It has {sum(1 for one, other in zip(question.split(), written.split()) if one != other) or 1} "
                      "word(s) heard a sound off of the documents' own, searched for as they write them")
            question = written
        self.named = self._search.named(question) if NAMED_PASSAGES is not None else []
        question = as_the_documents_write(question, self.named)
        # Whether anything is given is said by the question as it was asked; which passages, by the
        # question with its times named ("What day is it today?" is not a question about the documents
        # for the "December" that today is).
        said, question = question, with_its_times_named(question)
        alone = self._nearest(said)
        own = alone[0].score if alone else None
        # what has none of the documents' words and is not close is the nearest there is, and no more
        nearest_only = self._only_the_nearest(said, alone)
        if nearest_only:
            alone = []
        elif alone and question != said:
            alone = self._nearest(question) or alone
        # ... and together with what it follows: the questions asked of what the conversation is about;
        # after something that was not about the documents, nothing; and in a conversation that is
        # about nothing yet, the questions before it (FOLLOWS_THE_SUBJECT)
        subject = self._thread.subject if FOLLOWS_THE_SUBJECT else None
        aside = FOLLOWS_THE_SUBJECT and self._thread.aside
        if aside and earlier:
            print("[llm_engine] It follows something that was answered with nothing of the documents: searched for by itself")
        if subject is not None or aside:
            earlier = [] if aside else list(subject.questions)
        with_them = " ".join([*earlier, said])
        together = self._nearest(with_them) if earlier else []
        if self._only_the_nearest(with_them, together, said):
            together = []
        elif together and question != said:
            with_them = " ".join([*earlier, question])
            together = self._nearest(with_them) or together
        # the conversation's passages first, for a question that points back and says little by itself
        goes_on = bool(POINTS_BACK.search(A_TIME.sub(" ", question))
                       or SAYS_SHE_MISSED is not None and SAYS_SHE_MISSED.search(said) and earlier)
        by_this_much = SUBJECT_LEADS if subject is not None else FOLLOW_UP_LEADS
        leads = (bool(together) and by_this_much is not None and goes_on
                 and (not alone or together[0].score >= alone[0].score + by_this_much))
        if leads:
            found, asked, after = list(together), with_them, alone
        else:
            found, asked = list(alone), question
            after = together if together and (own is None or together[0].score >= own - FOLLOW_UP_WITHIN) else []
            # about something else: nothing of its own, or the documents as a whole, and it does not go on
            if ONLY_WHAT_GOES_ON_GETS_THE_CONVERSATIONS and not goes_on and (
                    not alone or (NAMES_HIS_OWN is not None and NAMES_HIS_OWN.search(said))
                    or alone[0].heading in (about.LIST_HEADING, about.ABOUT_HEADING)):
                after = []
        self.of_the_subject = ""
        of_it = self._of_the_subject(said, question, subject, bool(aside), leads, found, together)
        if of_it:
            found, asked, after, nearest_only = of_it, with_them, [], ""
            self.of_the_subject = of_it[0].file
            print(f"[llm_engine] It goes on about the document the conversation is about: {len(of_it)} passage(s) of it")
        self.asks_advice = bool((ADVICE_NOT_OF_A_CONVERSATION or ADVICE_IS_THOUGHT_THROUGH) and self._asks_advice(said, earlier))
        advises = self._conversations() if self.asks_advice and ADVICE_NOT_OF_A_CONVERSATION else ()
        leave_out = advises or self._conversations_left_out(said, subject, aside)
        if advises:
            before = len(found)
            found, after = [p for p in found if p.file not in advises], [p for p in after if p.file not in advises]
            if len(found) < before:
                    print(f"[llm_engine] It asks for advice: {before - len(found)} passage(s) of "
                      f"{len(advises)} conversation(s) are left out")
        elif leave_out:
            found, after = self._without(found, leave_out, asked), [passage for passage in after if passage.file not in leave_out]
        marks = [""] * len(found)
        their_list = self._their_list(said, found)
        # (what sets two matters side by side asks for the whole of neither, HALF_PASSAGES)
        halves = two_halves(said) if HALF_PASSAGES and found and not their_list and not nearest_only else ()
        whole = [] if their_list or halves else self._the_whole(said, asked, found)
        in_short = their_list or ([] if whole or halves else self._in_short(said, found))
        # (the document she is to judge, for JUDGE_NOTE)
        self.judging = (whole or in_short)[0].file if (whole or in_short) and not their_list and self._judges(said) else ""
        named_file = self._named_document(said) if SUBJECT_BY_ITS_WORDS and not (whole or in_short or halves) else None
        of_the_named = self._of_the_named_file(said, question, named_file, found) if named_file else []
        if of_the_named:
            found, marks, after, nearest_only = of_the_named, [""] * len(of_the_named), [], ""
            print(f"[llm_engine] It is asked of the document it names: {len(of_the_named)} passage(s) of it")
        searched: set = set()      # (what PASSAGES_AT_MOST may leave out)
        if whole:
            found, marks, after = whole, [" as the whole of it"] * len(whole), []
        elif in_short:
            found, after = in_short, []
            marks = [""] * len(found)
        elif found and PASSAGES_BY_WORDS:
            rest = self._the_rest(asked, found)
            found += rest
            marks += [" as the rest of it"] * len(rest)
            # the best by the words that it does not have yet: as many more are asked for as it has
            have = {(passage.file, passage.text) for passage in found}
            by_words = [passage for passage in self._search.by_words(asked, PASSAGES_BY_WORDS + len(found), BY_WORDS_WITHIN)
                        if (passage.file, passage.text) not in have
                        and passage.score >= found[0].score - BY_WORDS_SCORE_SPAN][:PASSAGES_BY_WORDS]
            found += by_words
            marks += [" by its words"] * len(by_words)
            # ... and what goes on about the document the conversation is about, or names one by its file's name, the
            # best by its own words there
            in_files = subject.files if subject is not None and goes_on else (named_file,) if named_file and not of_the_named else ()
            if not (self.of_the_subject or of_the_named):
                searched = {(passage.file, passage.text) for passage in found if passage.file not in in_files}
            if SUBJECT_BY_ITS_WORDS and in_files:
                have |= {(passage.file, passage.text) for passage in by_words}
                of_it = SUBJECT_BY_ITS_WORDS
                in_it = [passage for passage in self._search.by_words(question if subject is not None and goes_on
                                                                    else without_its_name(question, named_file),
                                                                    of_it + len(have), BY_WORDS_WITHIN, in_files)
                       if (passage.file, passage.text) not in have][:of_it]
                found += in_it
                marks += [" by its words"] * len(in_it)
            # ... and what asks after a chief by the title, the passages that have that title in short alone
            title = a_title(said) if BY_THE_TITLE else ""
            if title:
                have = {(passage.file, passage.text) for passage in found}
                by_title = [passage for passage in self._search.by_words(title, BY_THE_TITLE + len(have), BY_WORDS_WITHIN, in_files)
                            if (passage.file, passage.text) not in have][:BY_THE_TITLE]
                found += by_title
                marks += [" by its words"] * len(by_title)
        # ... and those that have what it names, under this name or another (NAMED_PASSAGES)
        of_the_named = [] if whole or in_short or nearest_only or not self.named else \
            self._search.of_the_named(self.named, asked, found, NAMED_PASSAGES, NAMED_IN)
        found += of_the_named
        marks += [""] * len(of_the_named)
        # ... and, of each thing it sets beside another or goes on about, the best of that thing's own documents
        sides = self._sides(said, goes_on or bool(THERE.search(said)), bool(aside))
        of_the_sides: list[Found] = []
        if not (whole or in_short or nearest_only):
            sought = asked
            if sides and earlier and (goes_on or THERE.search(said)):
                sought = with_them
            if sides:       # said of no side: without its names, and without those of what it follows
                sought = without_the_names(sought, self.named if sought is asked else self._search.named(sought))
            for files, outside in sides:
                of_the_sides += self._search.of_a_side(sought, files, outside, found + of_the_sides, SIDE_PASSAGES)
        found += of_the_sides
        marks += [""] * len(of_the_sides)
        # ... and, where the two are no things known by name, of each half of what it asks, the best
        of_halves = [] if sides else self._of_the_halves(halves, found)
        found += of_halves
        marks += [""] * len(of_halves)
        # ... and of each document it names by its file's name, when it names more than one, the best of each
        of_each = [] if in_short or nearest_only else self._of_each_named(said, asked, found)
        found += of_each
        marks += [""] * len(of_each)
        # ... and of each document under a folder it names by the whole of its name, the best
        in_folder = [] if in_short or nearest_only else self._in_the_named_folder(said, asked, found)
        found += in_folder
        marks += [""] * len(in_folder)
        # ... and of each other document that has a number it or what it was given has ("M-2057", "INV-1204"), the best
        linked = [] if in_short or nearest_only else self._linked(said, found)
        found += linked
        marks += [" by its words"] * len(linked)
        # ... and, of what asks after the user's own, the best of the documents that name him
        his_own = [] if whole or in_short or nearest_only or sides or not found else self._of_his_own(said, asked, found)
        found += his_own
        marks += [""] * len(his_own)
        have = {(passage.file, passage.text) for passage in found}
        searched -= {(passage.file, passage.text) for passage in after[:PASSAGES_FOR_FOLLOW_UP]}
        after = [passage for passage in after if (passage.file, passage.text) not in have][:PASSAGES_FOR_FOLLOW_UP]
        found += after
        marks += [""] * len(after)
        # (what was added after, by its words, its names or as his own, leaves out what was left out before)
        if leave_out and (advises or not sides and any(passage.file not in leave_out for passage in found)):
            for at in reversed(range(len(found))):
                if found[at].file in leave_out:
                    del found[at], marks[at]
        # ... and what points back while the conversation is about a document has that document's passages alone,
        # when it has any among them (SUBJECT_ALONE)
        alone_of = 0
        alone_in = subject.files if (subject is not None and goes_on and not aside and THE_DOCUMENT_ITSELF.search(said)
                                     and (named_file is None or named_file in subject.files)) else ()
        if SUBJECT_ALONE and alone_in and not sides and not self.named and not (whole or in_short or nearest_only):
            if any(passage.file in alone_in for passage in found):
                for at in reversed(range(len(found))):
                    if found[at].file not in alone_in:
                        del found[at], marks[at]
                        alone_of += 1
        begun = self._as_the_others_begin(question, found)
        found += begun
        marks += [" as its other paragraphs begin"] * len(begun)
        # ... and the pieces of a paragraph that stand between two that are given, each after the first of those
        between = [] if whole or in_short or nearest_only or not PIECES_BETWEEN or not hasattr(self._search, "between") \
            else self._search.between(asked, found, PIECES_BETWEEN)
        for piece in reversed(between):
            places = {(sentence.page, sentence.paragraph) for sentence in where.sentences(piece)}
            at = next((place + 1 for place, passage in enumerate(found) if passage.file == piece.file and passage.parts
                       and places & {(sentence.page, sentence.paragraph) for sentence in where.sentences(passage)}), len(found))
            found.insert(at, piece)
            marks.insert(at, "")
        if between:             # (a count, as below)
            print(f"[llm_engine] {len(between)} piece(s) of a paragraph that stood between two that were found are given with them")
        # ... and what asks how a conversation began or ended, its first or last passages, before the others
        ends = [] if whole or in_short or nearest_only else self._at_its_ends(said, found)
        if ends:
            have = {(passage.file, passage.text) for passage in ends}
            kept = [(passage, mark) for passage, mark in zip(found, marks) if (passage.file, passage.text) not in have]
            found, marks = ends + [passage for passage, _ in kept], [""] * len(ends) + [mark for _, mark in kept]
            print(f"[llm_engine] It asks how a conversation {'began' if AT_THE_START.search(said) else 'ended'}: "
                  f"{len(ends)} of its {'first' if AT_THE_START.search(said) else 'last'} passage(s) come first")
        # ... and what asks what a document it names is or comes to, the passages that document opens with
        opens = [] if whole or in_short or nearest_only or ends else self._as_it_opens(said, asked)
        if opens:
            have = {(passage.file, passage.text) for passage in found}
            first = {(passage.file, passage.text) for passage in opens}
            kept = [(passage, mark) for passage, mark in zip(found, marks) if (passage.file, passage.text) not in first]
            of_it = sorted((at for at, (passage, _mark) in enumerate(kept) if passage.file == opens[0].file),
                           key=lambda at: kept[at][0].score)
            less = set(of_it[:len(first - have)])
            kept = [one for at, one in enumerate(kept) if at not in less]
            found, marks = opens + [passage for passage, _ in kept], [""] * len(opens) + [mark for _, mark in kept]
            print(f"[llm_engine] It asks what a document it names comes to: the {len(opens)} passage(s) it opens with come first")
        # with where each stands in its document, when the index says: "policy.pdf (page 3, paragraphs 2 to 4) 0.86"
        # ... and of those found by the question's words, that they were: "... 0.70 by its words"
        print("[llm_engine] Passages: " + (", ".join(
            f"{passage.file} {f'({where.span(passage)}) ' if passage.parts else ''}{passage.score:.2f}{mark}"
            for passage, mark in zip(found, marks))
            or "none" + (f" (the nearest, at {own:.2f}, {nearest_only})" if nearest_only else ""))
            + ("; searched for as the conversation, which it says little without" if leads else ""))
        # (a line of its own, and no mark after the score: a report's log knows the marks one by one,
        # device/report.py, and leaves out a line of the passages that has another)
        if self.named:          # (counts: a name is the user's own, and is in no log)
            print(f"[llm_engine] It names {len({one.name for one in self.named})} thing(s) of the documents"
                  + (", heard a sound off" if any(one.heard for one in self.named) else "")
                  + f": {len(of_the_named)} more passage(s) that have them, under this name or another")
        if of_the_sides:        # (counts, as above)
            print(f"[llm_engine] It is asked of {len(sides)} thing(s), each with documents of its own: "
                  f"{len(of_the_sides)} more passage(s), the closest of those")
        if alone_of:            # (counts, as above)
            print(f"[llm_engine] It points back at what the conversation is about: {alone_of} passage(s) of other documents are left out")
        if his_own:             # (counts, as above)
            print(f"[llm_engine] It asks after the user's own: {len(his_own)} more passage(s) of the documents that name him")
        if in_short:
            print("[llm_engine] That is the list alone, for what asks of all the documents"
                  if found[0].heading == about.LIST_HEADING
                  else f"[llm_engine] That is its map in short, in place of its passages ({len(found[0].text)} characters)")
        self.not_sure = self._not_sure(said, found, own, leads, bool(whole or in_short), bool(earlier))
        searched -= {(passage.file, passage.text) for passage in ends + opens}
        if PASSAGES_AT_MOST and searched and len(found) > PASSAGES_AT_MOST:
            of_the_search = sorted((at for at, passage in enumerate(found) if (passage.file, passage.text) in searched),
                                   key=lambda at: found[at].score)
            out = set(of_the_search[:max(0, min(len(found) - PASSAGES_AT_MOST, len(of_the_search) - PASSAGES_ALWAYS))])
            if out:
                print(f"[llm_engine] {len(found)} passage(s) found, {len(out)} of the search alone left out, "
                      f"the least near")
                found = [passage for at, passage in enumerate(found) if at not in out]
        return found

    def _of_his_own(self, said: str, asked: str, found: list) -> list:
        """The HIS_OWN_PASSAGES closest to `asked` of the documents that name the user, that it was
        not given anyway, where `said` asks after his own (MINE) and his name is known."""
        name = state.active_user_name
        if not (HIS_OWN_PASSAGES and name and MINE.search(said)):
            return []
        files = tuple(dict.fromkeys(file for one in self._search.named(name) if not one.heard for file in one.files))
        return self._search.of_a_side(asked, files, False, found, HIS_OWN_PASSAGES) if files else []

    def _sides(self, said: str, goes_on: bool, aside: bool) -> list[tuple]:
        """What `said` is asked of, when that is one thing of the documents as against the rest, or
        two side by side: (the documents that are a thing's own, whether it is every document but
        those) for each, at the top of this file (SIDE_PASSAGES). `goes_on`: it points back at what
        was said; `aside`: the last thing asked was not about the documents. It also notes which
        thing the conversation is asked of from here (the thread's `side`)."""
        if SIDE_PASSAGES is None:
            return []
        things = list(dict.fromkeys(one.files for one in self.named if one.files))
        if len(things) > 1:                     # two things of the documents, side by side
            self._thread.side = None
            return [(files, False) for files in things]
        if things:
            if MINE.search(said) and COMPARES.search(said):     # one of them and the user's own
                self._thread.side = None
                return [(things[0], False), (things[0], True)]
            self._thread.side = (things[0], False)
            # named with little else, after something else: looked for where the thing is written of
            return [self._thread.side] if goes_on and not aside else []
        if not goes_on:                         # it names nothing and stands alone: asked of no thing any more
            self._thread.side = None
        if self._thread.side is None or aside:
            return []
        if MINE_SAID.search(said):              # the user's own, as against the thing so far
            self._thread.side = (self._thread.side[0], True)
        return [self._thread.side]

    def _of_the_halves(self, halves: tuple, found: list) -> list:
        """Of each of `halves` (two_halves), the HALF_PASSAGES closest to it by itself and the best that
        has its words, those that are not among `found`."""
        have, more = {(passage.file, passage.text) for passage in found}, []
        for half in halves:
            for passage in [*self._search.find(half, HALF_PASSAGES, PASSAGE_MIN_SCORE),
                            *self._search.by_words(half, HALF_PASSAGES, BY_WORDS_WITHIN)]:
                if (passage.file, passage.text) not in have:
                    have.add((passage.file, passage.text))
                    more.append(passage)
        if halves:          # (a count: what was asked is the user's own)
            print(f"[llm_engine] It sets two things side by side: {len(more)} more passage(s), the best of each")
        return more

    def _of_the_subject(self, said: str, question: str, subject, aside: bool, leads: bool, found: list[Found],
                        together: list[Found]) -> list[Found]:
        """What `said` is given when the conversation is about one document, it names no other and
        asks something, the closest passage of that document comes FOLLOWS_FROM of it or more, and
        nothing of another comes closer than that by more than FOLLOW_UP_WITHIN
        (FOLLOWS_THE_DOCUMENT): the passages of that document closest to it, then those of it that
        have its words, then those of it that were found; else [], and it is weighed as before."""
        if not FOLLOWS_THE_DOCUMENT or subject is None or aside or leads or self.named or self._named_document(said):
            return []
        if not (ASKS is None or ASKS.search(said) or REQUEST.search(said)) or ends_the_conversation(said) \
                or (THE_CLOCK is not None and THE_CLOCK.match(said)):
            return []
        files = tuple(file for file in subject.files if file != about.LIST_FILE)
        if len(files) != 1:
            return []
        closest = [passage for passage in self._search.find(question, FOLLOWS_AMONG, FOLLOWS_FROM)
                   if passage.file == files[0]][:FOLLOWS_THE_DOCUMENT]
        if not closest or closest[0].score < FOLLOWS_FROM:
            return []
        if found and found[0].file != files[0] and found[0].score > closest[0].score + FOLLOW_UP_WITHIN:
            return []       # what it found of another document is closer: it is about that
        have, of_it = set(), []
        for passage in [*closest, *self._search.by_words(question, FOLLOWS_THE_DOCUMENT, BY_WORDS_WITHIN, files),
                        *found, *together]:
            if passage.file == files[0] and (passage.file, passage.text) not in have:
                have.add((passage.file, passage.text))
                of_it.append(passage)
        return of_it[:PASSAGES]

    def _names_others(self, said: str) -> bool:
        """Whether `said` names another document than the one it is asked of: two are named by words of
        their names and not one alone after "the" ("Does the guide mention LedgerAI?" is asked of the
        guide), and it may set them side by side."""
        named, by_pointing = documents_named(said, self._search.files())
        return len(named) > 1 and sum(by_pointing.values()) != 1

    def _of_the_named_file(self, said: str, question: str, file: str, found: list[Found]) -> list[Found]:
        """What `said`, which names the document `file` by its file's name and is searched for as `question`, is given when
        the best of what was found is of another (BY_NAME_ASKED_OF_IT): the passages of `file` closest to it without
        the name's own words, then those of it that have its words, then those of it that were found;
        else [], and it is weighed as before."""
        if not BY_NAME_ASKED_OF_IT or not found or found[0].file == file \
                or self._names_others(said):
            return []
        asked = without_its_name(question, file) or question
        have, of_it = set(), []
        for passage in [*self._search.of_a_side(asked, (file,), False, [], BY_NAME_ASKED_OF_IT),
                        *self._search.by_words(asked, BY_NAME_ASKED_OF_IT, BY_WORDS_WITHIN, (file,)), *found]:
            if passage.file == file and (passage.file, passage.text) not in have:
                have.add((passage.file, passage.text))
                of_it.append(passage)
        return of_it[:PASSAGES] + self._beside_it(asked, file, of_it[:PASSAGES])

    def _linked(self, said: str, found: list[Found]) -> list[Found]:
        """Of the documents that have a number that `said` or one of `found` has (IDENTIFIER: a matter, an
        invoice, a policy number), and are not among `found`, the first passage of each that has it, with
        the score of what had it first; then the same of what those have, LINK_HOPS times in all, and
        LINKED at the most."""
        if not LINKED:
            return []
        files = {passage.file for passage in found}
        documents = set(self._search.files())
        seen: set = set()
        # (with the file's path, "Invoices 2026/INV-1192.txt", whose number its passage may not have; not what is
        # written about the documents: the list names every invoice's file)
        sources = [(said, found[0].score if found else 0.0)] + [(f"{passage.file}\n{passage.heading}\n{passage.text}", passage.score)
                                                                 for passage in found if passage.file in documents]
        linked: list[Found] = []
        for _ in range(LINK_HOPS):
            more = []
            for text, score in sources:
                for number in IDENTIFIER.findall(text):
                    if number in seen:
                        continue
                    seen.add(number)
                    for passage in self._search.having(number, len(files) + LINKED):
                        if passage.file not in files and len(linked) + len(more) < LINKED:
                            files.add(passage.file)
                            more.append(dataclasses.replace(passage, score=score))
            linked += more
            sources = [(f"{passage.file}\n{passage.heading}\n{passage.text}", passage.score) for passage in more]
        if linked:          # (a count: the numbers are the user's own)
            print(f"[llm_engine] {len(linked)} passage(s) of other documents that have a number it or its passages have")
        return linked

    def _of_each_named(self, said: str, asked: str, found: list[Found]) -> list[Found]:
        """The best passage of each document `said` names by its file's name, of those it was not given,
        where it names two to BY_NAME_EACH ("Does the grant budget add up to what the application asks
        for?" names budget.md and application_draft.md). A name that several files have ("notes.txt" in
        three folders) names none of them here."""
        if not BY_NAME_EACH:
            return []
        files = self._search.files()
        names = [file.rsplit("/", 1)[-1] for file in files]
        named = [file for file in documents_named(said, files)[0] if names.count(file.rsplit("/", 1)[-1]) == 1]
        if not 1 < len(named) <= BY_NAME_EACH:
            return []
        have, more = {passage.file for passage in found}, []
        for file in named:
            if file not in have:
                more += self._search.of_a_side(without_its_name(asked, file) or asked, (file,), False, found + more, 1)
        if more:            # (a count: a file's name is the user's own)
            print(f"[llm_engine] It names {len(named)} documents by their files' names: {len(more)} more passage(s), the best of each")
        return more

    def _in_the_named_folder(self, said: str, asked: str, found: list[Found]) -> list[Found]:
        """Of the documents under the folder `said` names by the whole of its name (IN_THE_NAMED_FOLDER),
        the best passage of each that `found` has nothing of, closest first. Of two folders named, the
        longer name; a name that two folders have names neither."""
        if not IN_THE_NAMED_FOLDER:
            return []
        files = self._search.files()
        folders = {file.rsplit("/", depth)[0] for file in files for depth in range(1, file.count("/") + 1)}
        by_name: dict = {}
        for folder in folders:
            by_name.setdefault(as_said(folder.rsplit("/", 1)[-1]), []).append(folder)
        said = as_said(said)
        named = [name for name, theirs in by_name.items() if len(theirs) == 1 and len(name.split()) > 1
                 and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", said)]
        if not named:
            return []
        name = max(named, key=len)
        folder = by_name[name][0] + "/"
        have = {passage.file for passage in found}
        under = tuple(file for file in files if file.startswith(folder) and file not in have)
        best: dict = {}
        written = r"[\s_-]*".join("(?:and|&)" if word == "and" else re.escape(word) for word in name.split())
        sought = re.sub(rf"(?i)(?<!\w){written}(?!\w)", "", asked).strip() or asked
        for passage in self._search.of_a_side(sought, under, False, found, 4 * IN_THE_NAMED_FOLDER) if under else ():
            best.setdefault(passage.file, passage)
        more = list(best.values())[:IN_THE_NAMED_FOLDER]
        if more:            # (a count: a folder's name is the user's own)
            print(f"[llm_engine] It names a folder: {len(more)} more passage(s), the best of each document under it")
        return more

    def _beside_it(self, asked: str, file: str, of_it: list[Found]) -> list[Found]:
        """Of the other documents in the folder of the named document `file`, the best passage of
        each for `asked`, closest first, as many as leave the passages at PASSAGES (NAMED_IN_A_FOLDER);
        nothing of a document at the top. "What have I spent on the car, receipt by receipt?" names
        "about_the_car.md", and the receipts are the other documents of its folder."""
        if not NAMED_IN_A_FOLDER or "/" not in file or len(of_it) >= PASSAGES:
            return []
        folder = file.rsplit("/", 1)[0] + "/"
        beside = tuple(other for other in self._search.files() if other.startswith(folder) and other != file)
        best: dict = {}
        for passage in self._search.of_a_side(asked, beside, False, of_it, 4 * PASSAGES) if beside else ():
            best.setdefault(passage.file, passage)
        return list(best.values())[:PASSAGES - len(of_it)]

    def _not_sure(self, said: str, found: list[Found], own: Optional[float], leads: bool, whole: bool,
                  follows: bool) -> str:
        """Why the search is not sure of `found`, what it gives for `said`, in the log's words, or ""
        when it is sure (the top of this file, SURE_FROM, says when): `own` is what the best passage
        scores for `said` alone, `leads` whether it was searched for as the conversation, `whole`
        whether it is given the whole of a document, `follows` whether something was said before it
        in this conversation."""
        # ... also when nothing was found, so that what she is given then has the note: on the Orin NX on 20 December
        # "Well, let's develop a plan to ..." found nothing close, and was answered in two sentences with no plan
        plans = bool(THINKS_WITH is not None and THINKS_WITH.search(said) and not asks_for_his_own(said))
        self.thinks_with = bool((plans or ADVICE_IS_THOUGHT_THROUGH and self.asks_advice
                                 and not self._advice_of_the_documents(said, found))
                                and not whole and not WHOLE.search(said))
        if self.thinks_with and found and not (self.named or self._named_document(said) or self.of_the_subject):
            return "this asks her to think with him"
        if not found or SURE_FROM is None or own is None or own >= SURE_FROM or leads or whole:
            return ""
        if follows and self.gave and (POINTS_BACK.search(A_TIME.sub(" ", said)) or WHOLE.search(said)):
            return ""       # it goes on from an answer that was read from the documents
        if HIS_OWN_IS_LOOKED_UP and asks_for_his_own(said):
            return ""
        if self.named or self._named_document(said) or self.of_the_subject:
            return ""       # it names a document or a thing of them, or goes on about one, and is asked of that
        if RARE_TOGETHER and self._search.rare_words_together(said, RARE_IN, RARE_PASSAGES) >= RARE_TOGETHER:
            return ""
        return f"the nearest, at {own:.2f}, is not close"

    def _advice_of_the_documents(self, said: str, found: list[Found]) -> bool:
        """Whether `said`, which asks for advice ("What tyre pressures should I run?"), asks what
        one passage says: ADVICE_OF_THE_DOCUMENTS or more of its rare words stand in one
        (RARE_IN, RARE_PASSAGES), and the best of `found` is one the search is sure of (SURE_FROM).
        Then it is weighed as any question, and its passages are read. Among 5,000 notes of a
        household, "Well, let's start a new plan." had two such words in one (best 0.58), and the
        car's three had 0.67 to 0.78."""
        return bool(ADVICE_OF_THE_DOCUMENTS and found and (SURE_FROM is None or max(one.score for one in found) >= SURE_FROM)
                    and self._search.rare_words_together(
            said, RARE_IN, RARE_PASSAGES) >= ADVICE_OF_THE_DOCUMENTS)

    def _nearest(self, text: str) -> list[Found]:
        """The passages closest to `text`: the best PASSAGES_ALWAYS, and those within
        PASSAGE_SCORE_SPAN of the best one, PASSAGES at the most and none under PASSAGE_MIN_SCORE."""
        found = self._search.find(text, PASSAGES, PASSAGE_MIN_SCORE)
        return [passage for place, passage in enumerate(found)
                if place < PASSAGES_ALWAYS or passage.score >= found[0].score - PASSAGE_SCORE_SPAN]

    def _only_the_nearest(self, text: str, found: list[Found], said: str = "") -> str:
        """Why `found`, the passages closest to `text`, are that and no more, in the log's words, or
        "" when they are more: what was said ends the conversation (AN_ENDING_GETS_NOTHING) or asks
        for the time or the day (THE_CLOCK), whatever they score; or none scores WEAK_UNDER, and
        `text` is a remark (it does not ask for
        something: ASKS), or what was said is asked of herself (TO_HER; `said`, when `text` is that
        together with what was said before it), or no passage of the documents has WEAK_WITH of
        the words of `text`."""
        said = said or text
        if not found:
            return ""
        if AN_ENDING_GETS_NOTHING and ends_the_conversation(said):
            return "is not given, as this ends the conversation"
        if ONLY_THANKS and only_thanks(said):
            return "is not given, as this is thanks alone"
        if THE_CLOCK is not None and THE_CLOCK.match(said):
            return "is not given, as this asks for the time or the day"
        if MADE_UP is not None and MADE_UP.search(said) and not MINE.search(said) and not self._named_document(said):
            return "is not given, as this asks her to make something up"
        if REMARKS_GET_NO_MESSAGES and ASKS is not None and not ASKS.search(text) and not REQUEST.search(said) \
                and not (self.named or self._named_document(said) or OF_A_CONVERSATION.search(said) or WHOLE.search(said)) \
                and set(passage.file for passage in found) <= set(self._conversations()):
            return "is not given, as this asks for nothing and they are messages"
        if WEAK_UNDER is None or found[0].score >= WEAK_UNDER:
            return ""
        # Each reason is words written here, with no bracket in them: the report by Telegram knows the line
        # by its shape, and a reason made of what was said would carry it out (device/report.py, _NO_PASSAGES).
        if ASKS is not None and not ASKS.search(text) and not REQUEST.search(said):
            return "is not close, and this asks for nothing"
        if TO_HER is not None and TO_HER.search(said) and not REQUEST.search(said):
            return "is not close, and this is asked of herself"
        if HIS_OWN_IS_LOOKED_UP and asks_for_his_own(said) and not told.about(said):
            return ""
        # ... nor when it names a document or a thing of them: "In the white paper, who is the CFO?" and "Who is
        # Don Alfa?" were given nothing (the Mac with the Orin NX's index, 22 December), their words being few of the passages'
        if self.named or self._named_document(said):
            return ""
        written_out = (TITLES_WRITTEN_OUT or {}).get(a_title(said))
        if written_out and self._search.has_of_its_words(written_out) >= WEAK_WITH:
            return ""
        return "has none of its words" if self._search.has_of_its_words(text) < WEAK_WITH else ""

    def _as_the_others_begin(self, question: str, found: list[Found]) -> list[Found]:
        """For a question that asks for all of something: how the paragraphs begin of which nothing
        was found, under each heading that BEGINNINGS_FROM or more of `found` stand under. One more
        passage for each such heading, a line for each paragraph, which says where it stands as the
        others do, so that it is written among them in the document's order (`_as_passages`)."""
        if not BEGINNINGS_FROM or not ASKS_FOR_ALL.search(question):
            return []
        under: dict = {}
        for passage in found:
            if passage.parts:
                under.setdefault((passage.file, passage.heading), []).append(passage)
        begun = []
        for (file, heading), passages in under.items():
            if len(passages) < BEGINNINGS_FROM:
                continue
            begins = self._search.begins(file, heading)
            if len(begins) > BEGINNINGS_OF:
                continue
            # a later piece of a long paragraph has the start of its first sentence, ending in "...": not the paragraph
            given = {(sentence.page, sentence.paragraph) for passage in passages
                     for sentence in where.sentences(passage) if not sentence.text.endswith("...")}
            text, parts = "", []
            for page, paragraph, said in begins:
                if (page, paragraph) in given:
                    continue
                if len(said) > BEGINNING_CHARS:
                    said = said[:BEGINNING_CHARS].rsplit(" ", 1)[0] + " ..."
                parts.append((len(text), page, paragraph, 1))
                text += said + "\n"
            if parts:
                begun.append(Found(file=file, heading=heading, text=text[:-1], score=passages[0].score, parts=tuple(parts)))
        return begun

    def _the_whole(self, said: str, asked: str, found: list[Found]) -> list[Found]:
        """For what asks for the whole of something (WHOLE): every passage of the document that the
        best passage of `found` is of, in its order, when that document is short; else nothing.
        What is written about the documents (their list, llm/about.py) is not a document."""
        judges = self._judges(said)
        if not WHOLE_UP_TO or not (WHOLE.search(said) or judges):
            return []
        of_a_document = [passage for passage in found if passage.heading not in (about.LIST_HEADING, about.ABOUT_HEADING)]
        file = (self._the_one_it_judges(said, found) if judges and not WHOLE.search(said)
                else self._named_document(said) or (of_a_document[0].file if of_a_document else None))
        return self._search.all_of(file, asked, WHOLE_UP_TO) if file else []

    def _the_one_it_judges(self, said: str, found: list) -> Optional[str]:
        """The document what judges (`_judges`) is of: the one it names by its file's name; the only
        conversation, for "my messages" or "the chat"; the only workbook, for "my expenses" or "the
        invoices"; else the one the best passage of `found` is of. On the Mac with the Orin NX's index,
        22 December, "What are the risks in my expenses?" was given the paper, whose passages say "risk"."""
        named = self._named_document(said)
        if named:
            return named
        files = self._search.files()
        if not ONE_OF_THEM.search(said) and self._goes_on_judging(said):
            return self._goes_on_judging(said)
        if OF_A_CONVERSATION.search(said):
            conversations = self._conversations()
            if len(conversations) == 1:
                return conversations[0]
        if re.search(r"\b(expenses|spending|purchases|invoices?|spreadsheet|workbook|numbers)\b", said, re.IGNORECASE):
            workbooks = [file for file in files if WORKBOOK.search(file)]
            if len(workbooks) == 1:
                return workbooks[0]
        of_a_document = [passage for passage in found if passage.heading not in (about.LIST_HEADING, about.ABOUT_HEADING)]
        return of_a_document[0].file if of_a_document else None

    def _judges(self, said: str) -> bool:
        """Whether `said` asks her to judge a document as a whole (JUDGES) that it names (ONE_OF_THEM, or
        by its file's name), or goes on judging the one the conversation is about (`_goes_on_judging`)."""
        if JUDGES is None:
            return False
        names = ONE_OF_THEM.search(said) or (BY_ITS_NAME and named_document(said, self._search.files()))
        return bool(JUDGES.search(said) and names) or (not names and self._goes_on_judging(said) is not None)

    def _goes_on_judging(self, said: str) -> Optional[str]:
        """The document the conversation is about (the thread's subject, one), when `said` judges, asks
        advice or what she would do (JUDGES, ADVISES, GOES_ON_JUDGING) and points back or is short
        (POINTS_AT_IT, JUDGES_SHORT); else None."""
        subject = self._thread.subject if FOLLOWS_THE_SUBJECT else None
        files = [file for file in (subject.files if subject is not None else ()) if file != about.LIST_FILE]
        if len(files) != 1 or not (JUDGES.search(said) or ADVISES.search(said) or GOES_ON_JUDGING.search(said)):
            return None
        if not (POINTS_AT_IT.search(said) or len(re.findall(r"[a-z']+", said.lower())) <= JUDGES_SHORT):
            return None
        return files[0]

    def _named_document(self, said: str) -> Optional[str]:
        """The document `said` names by its file's name (BY_ITS_NAME, named_document), or None."""
        if not BY_ITS_NAME:
            return None
        file = named_document(said, self._search.files())
        if file:
            print("[llm_engine] It names a document by its file's name: that one is the one asked about")
        return file

    def _asks_advice(self, said: str, earlier: list) -> bool:
        """Whether `said` asks for advice, a plan or what he should do (ADVISES, THINKS_WITH), or goes on
        from such a thing asked earlier in this conversation (`earlier`) with nothing asked of a document
        since; not when it speaks of messages, asks for a fact of his own, for the whole of something or
        of a document by its name or kind."""
        files = None

        def advises(text: str) -> Optional[bool]:
            nonlocal files
            if OF_A_CONVERSATION.search(text):
                return False
            if ADVISES.search(text):    # "Where do I begin?" asks of him, and for no fact of his
                return not WHOLE.search(text)
            if THINKS_WITH is not None and THINKS_WITH.search(text):
                return not (asks_for_his_own(text) or WHOLE.search(text))
            if re.match(r"\W*(?:(?:and|but|so|or|what)\s+)?if\b", text, re.IGNORECASE):
                return None     # "And if I'm tired?": a case put to what was advised, and no fact of his
            if files is None:
                files = self._search.files()
            if (asks_for_his_own(text) or WHOLE.search(text) or OTHER_THAN_A_CONVERSATION.search(text)
                    or (BY_ITS_NAME and named_document(text, files))):
                return False
            return None         # it says neither

        does = advises(said)
        # what goes on from it is a remark ("It's a bakery.") or points back ("And if I'm tired?"); a question of its
        # own ("Who is Jonas?") is not
        if does is None and earlier and (POINTS_BACK.search(A_TIME.sub(" ", said))
                                         or not ((ASKS is not None and ASKS.search(said)) or REQUEST.search(said))):
            for text in reversed(earlier[-ADVICE_GOES_ON_FOR:]):
                does = advises(text)
                if does is not None:
                    break
        return bool(does)

    def _worked_out(self, said: str, found: list) -> tuple:
        """The workbook `said` asks a figure of (`_workbook_for`), every passage of it, and what is worked
        out of it for `said` (sums.worked_out); or [] and ""."""
        if not SUMS_ARE_WORKED_OUT or not SUMS_READ_UP_TO or OF_A_CONVERSATION.search(said):
            return [], ""
        of_documents = [passage for passage in found
                        if passage.heading not in (about.LIST_HEADING, about.ABOUT_HEADING, about.WHOLE_HEADING)]
        of_the_first = [passage for passage in of_documents if passage.file == of_documents[0].file]
        workbook = self._workbook_for(said, of_the_first)
        worked_out = sums.worked_out(said, workbook) if workbook else ""
        return (workbook, worked_out) if worked_out else ([], "")

    def _workbook_for(self, said: str, of_the_first: list) -> list:
        """Every passage of the workbook `said` asks a figure of (SUMS_READ_UP_TO, sums.worked_out): the document
        the best passage is of, when it is one, or else one that has a sheet `said` names, or the only one
        there is when `said` says "period" or "sheet". Or []."""
        if not sums.ACROSS.search(said) and not sums.HOW_MUCH.search(said):
            return []
        if of_the_first and WORKBOOK.search(of_the_first[0].file):
            return self._search.all_of(of_the_first[0].file, said, SUMS_READ_UP_TO)
        workbooks = [file for file in self._search.files() if WORKBOOK.search(file)]
        for file in workbooks:
            whole = self._search.all_of(file, said, SUMS_READ_UP_TO)
            headings = {passage.heading for passage in whole if passage.heading}
            if any(re.search(rf"\b{re.escape(heading)}\b", said, re.IGNORECASE) for heading in headings) or (
                    OF_THE_SHEETS.search(said) and len(workbooks) == 1):
                return whole
        return []

    def _at_its_ends(self, said: str, found: list[Found]) -> list[Found]:
        """The first passages of the conversation `said` asks how it began, or the last of the one it asks
        how it ended (AT_ITS_ENDS): of the conversation among `found` that comes first, or of the only one
        there is when it speaks of a conversation; none when it asks both, or neither."""
        start, end = AT_THE_START.search(said), AT_THE_END.search(said)
        if not AT_ITS_ENDS or bool(start) == bool(end):
            return []
        conversations = self._conversations()
        of = [file for file in dict.fromkeys(passage.file for passage in found) if file in conversations]
        if not of and len(conversations) == 1 and OF_A_CONVERSATION.search(said):
            of = list(conversations)
        if not of:
            return []
        # (under a heading that says which end they are and its day: a message says its day without the year)
        day = chats.its_day(self._search.facts_of(of[0]), bool(start))
        heading = (f"its first messages, from {day}, which is when it began" if start
                   else f"its last messages, up to {day}, which is when it ended") if day else ""
        return [dataclasses.replace(passage, heading=heading) if heading else passage
                for passage in self._search.ends_of(of[0], said, bool(start), AT_ITS_ENDS)]

    def _as_it_opens(self, said: str, asked: str) -> list[Found]:
        """The first passages of the document `said` names, where it asks what that document is or
        comes to (WHAT_IT_COMES_TO, in words that are not of its name); not of a conversation, whose
        first messages say nothing of it."""
        if not OPENS_WITH:
            return []
        file = self._named_document(said)
        if not file or file in self._conversations() or not WHAT_IT_COMES_TO.search(without_its_name(said, file)):
            return []
        return self._search.ends_of(file, asked, True, OPENS_WITH)

    def _conversations(self) -> tuple:
        """The documents that are a conversation he exported."""
        facts = self._search.every_fact()
        return tuple(file for file in self._search.files() if chats.is_one(facts.get(file, {})))

    def _conversations_left_out(self, said: str, subject, aside: bool) -> tuple:
        """The conversations he exported that are left out of what `said` is given (NOT_OF_A_CONVERSATION):
        all of them when it asks of another document, by its file's name or by what it is, or the
        conversation is about another document; none when it speaks of messages."""
        if not NOT_OF_A_CONVERSATION or OF_A_CONVERSATION.search(said):
            return ()
        files = self._search.files()
        conversations = self._conversations()
        if not conversations:
            return ()
        named = named_document(said, files) if BY_ITS_NAME else None
        if named in conversations:
            return ()
        of_the_subject = set(subject.files) - {about.LIST_FILE} if subject is not None and not aside else set()
        about_another = bool(of_the_subject) and not of_the_subject & set(conversations)
        if not (named or OTHER_THAN_A_CONVERSATION.search(said) or about_another):
            return ()
        return conversations

    def _without(self, found: list[Found], conversations: tuple, asked: str) -> list[Found]:
        """`found` without the passages of `conversations`, and, when fewer than PASSAGES_ALWAYS are
        left, as many more of the other documents as it had."""
        kept = [passage for passage in found if passage.file not in conversations]
        if len(kept) == len(found):
            return found
        left_out = len(found) - len(kept)
        if len(kept) < PASSAGES_ALWAYS:
            kept += self._search.of_a_side(asked, conversations, True, kept, left_out)
        if not any(passage.heading not in (about.LIST_HEADING, about.ABOUT_HEADING) for passage in kept):
            return found        # nothing of the other documents but what is written about them: what was found
        print(f"[llm_engine] It asks of another document than a conversation: {left_out} "
              f"passage(s) of {len(conversations)} conversation(s) are left out")
        return kept

    def _their_list(self, said: str, found: list[Found]) -> list[Found]:
        """For what asks what all the documents are, or which there are: their list (llm/about.py),
        which says of each what it is as a whole, and nothing else. When the list is the best of
        `found` and what was said speaks of all of them; and whatever was found, when it speaks of
        the documents and names nothing else (`names_only_the_documents`): on a device whose other
        document is a short workbook "Summarize all my documents." found the workbook first, and
        was given that whole."""
        # ("What can you tell me about the documents that I have?" is given what is written about each beside it)
        only_them = ((names_only_the_documents(said) and not TELLS_OF_IT.search(said))
                     or (ON_THE_DEVICE is not None and ON_THE_DEVICE.search(said)))
        if not MAP_CHARS or not (THE_WHOLE_OF_IT.search(said) or WHICH_THERE_ARE.search(said) or only_them):
            return []
        if found and found[0].heading == about.LIST_HEADING and ALL_OF_THEM.search(said):
            return [found[0]]
        if only_them:
            their_list = (next((passage for passage in found if passage.heading == about.LIST_HEADING), None)
                          or self._search.their_list(said))
            return [their_list] if their_list else []
        return []

    def _in_short(self, said: str, found: list[Found]) -> list[Found]:
        """For what asks what a document is as a whole (THE_WHOLE_OF_IT): the whole of the document
        that the best of `found` is of, in short, from its map; else nothing."""
        judges = self._judges(said)
        named = self._the_one_it_judges(said, []) if judges else None
        if not MAP_CHARS or not (found or named):
            return []
        # (the list says what each document is about, so it is close to what asks about one of them)
        first = next((passage for passage in found if passage.heading != about.LIST_HEADING), None)
        if first is None and named:
            first = Found(file=named, heading="", text="", score=1.0)
        if first is None or not (THE_WHOLE_OF_IT.search(said) or judges
                                 or (first.heading == about.ABOUT_HEADING and TELLS_OF_IT.search(said))):
            return []
        named = named or self._named_document(said)
        if named and named != first.file:
            first = next((passage for passage in found if passage.file == named), None) or dataclasses.replace(first, file=named)
        in_short = self._search.in_short(first.file, MAP_CHARS, with_its_times_named(said), first.score)
        return [in_short] if in_short else []

    def _the_rest(self, asked: str, found: list[Found]) -> list[Found]:
        """The passages that `found` lacks of the document its best passage is of, when that document
        is short, MOST_OF_IT of it or more was found, and at least two tables have totals.
        Keep every sheet even when the currencies differ and no sum is safe. "What did I spend?" found three of a
        workbook's four pieces, and the total she gave was of two sheets of three. (Given to every
        question that found most of a short document, a quarter of the household's questions had a
        tenth more to read, for nothing.)"""
        of_a_document = [passage for passage in found if passage.heading not in (about.LIST_HEADING, about.ABOUT_HEADING)]
        if not MOST_OF_IT or not of_a_document:
            return []
        whole = self._search.all_of(of_a_document[0].file, asked, WHOLE_UP_TO)
        have = {(passage.file, passage.text) for passage in found}
        rest = [passage for passage in whole if (passage.file, passage.text) not in have]
        return rest if rest and len(whole) - len(rest) >= max(2, MOST_OF_IT * len(whole)) and len(sums.totals(whole)) >= 2 else []

    def _counted(self, found: list[Found], said: str = "") -> str:
        """What the ingest counted of the documents that the passages in `found` are of (COUNTED), a
        line a document, with its times worked out when `said` asks of them (OVER_TIME); "" when nothing
        is counted of any of them."""
        if COUNTED is None:
            return ""
        lines, files = [], []
        for passage in found:
            if passage.file in files or passage.heading == about.LIST_HEADING:
                continue
            files.append(passage.file)
            what = chats.described(self._search.facts_of(passage.file))
            if what and len(lines) < COUNTED_OF:
                given = sum(1 for other in found if other.file == passage.file and other.heading != about.ABOUT_HEADING)
                lines.append(COUNTED.format(file=passage.file, what=what,
                                            part=IN_SHORT if passage.heading == about.WHOLE_HEADING
                                            else ONLY_A_PART if given < self._search.how_many_of(passage.file) else ""))
                times = chats.over_time(self._search.facts_of(passage.file)) if OVER_TIME and chats.OF_ITS_TIMES.search(said) else ""
                if times:
                    lines.append(OVER_TIME.format(file=passage.file, what=times))
        return "\n".join(lines)

    def said_in(self, answer: str, found: list[Found], question: str = "") -> list:
        """The sentences of the passages in `found` that `answer`, given
        to `question`, most likely rests on, likeliest first, each with
        its file, page, paragraph and number and how nearly it says what
        the answer says (ingest/where.py). It runs the embedding model, on
        the CPU, which the voice runs on too, so not while an answer is
        awaited or spoken: the app does not call it, the tools that
        measure do (tools/simulate/)."""
        return self._search.said_in(answer, found, question)

    def load(self) -> bool:
        """Load the model onto the GPU. Called once, during the boot."""
        if self._loaded:
            return True
        try:
            import llama_cpp

            self.load_search()
            model_path = str(MODELS_DIR / LLM_MODEL_FILE)
            print(f"[llm_engine] Loading {model_path}...")
            t0 = time.monotonic()
            self._llm = llama_cpp.Llama(
                model_path=model_path,
                n_ctx=N_CTX,
                n_gpu_layers=N_GPU_LAYERS,
                # With every layer on the GPU more threads make nothing
                # faster; one leaves the processor to the microphone.
                n_threads=1,
                chat_format="qwen",
                verbose=False,
            )
            _name_the_sequence(self._llm)
            _wait_for_each_batch(self._llm, llama_cpp.llama_synchronize)
            try:
                self._formatter = _its_own_chat(self._llm)
            except Exception as e:
                # A model that thinks would then think aloud: said here, where it is looked for.
                print(f"[llm_engine] The model's own chat template is not used, and its chat is given as ChatML: {e}")
            if self._formatter is not None:
                print("[llm_engine] The model is given its chat as its own file says, with thinking off")
            # Read the instructions now, so that no question waits for it: kept as read, or, when
            # that cannot be, read as the beginning of a prompt.
            if not self._keep_the_instructions():
                self._read_the_instructions()
            self._loaded = True
            print(f"[llm_engine] Model loaded in {time.monotonic()-t0:.1f}s")
            return True
        except Exception as e:
            print(f"[llm_engine] Failed to load: {e}")
            import traceback
            traceback.print_exc()
            return False

    def unload(self) -> None:
        """Let the model go. The app never does: it ends with the board. The tools that load
        the engine on a Mac do, before they end (tools/simulate): llama.cpp's build for the Mac's
        GPU stops the process with an assertion when it is taken down with a model still loaded
        (ggml-metal-device.m, "rsets->data count"; llama-cpp-python 0.3.38), and a run in which
        everything went well then ends as one that failed."""
        with gpu_lock:
            llm, self._llm, self._loaded = self._llm, None, False
            self._kept = self._formatter = self._turns = None
            if llm is not None and hasattr(llm, "close"):
                llm.close()

    def reply(
        self,
        prompt: str,
        turn_history: list,
        abort_event: Optional[threading.Event] = None,
        given: Optional[Callable[[list], None]] = None,
    ) -> Iterator[str]:
        """The reply to `prompt`, one sentence at a time, each as soon as the
        model has finished it; a long first sentence in two parts, the first
        as soon as the model has written it (FIRST_PART_CHARS).

        Args:
            prompt: what the user said
            turn_history: the turns before it, as {"role": ..., "content": ...} dicts
            abort_event: set to stop generating; nothing more is given then
            given: called with the passages the model is given for it (none: an
                empty list), as soon as that is settled and before the model
                reads them, which is where the wait is; twice for what the search
                is not sure of and she does not know without them: [] first, then
                the passages

        What the search is not sure of (`find`, SURE_FROM) she is asked
        without first: when she answers, that is the reply, and nothing was
        read for it; when she begins as one who does not know, nothing of
        that is given, and she is asked again with the passages.
        """
        asked = time.monotonic()
        earlier = [turn["content"] for turn in turn_history if turn["role"] == "user"]
        self._conversation = [turn["content"] for turn in turn_history]
        self._thread.keep_to(earlier)
        if not earlier:
            self.put_away()         # a new conversation: the one before it has ended
        found = self.find(prompt, earlier)
        # What it is given of earlier conversations, and the passages that were read then
        of_earlier, read_then, instead = self._recalls(prompt, earlier, found)
        found = ([] if instead else found) + read_then
        self.timing = timing = {"search_s": time.monotonic() - asked}
        # What it asks of a workbook is worked out by the code (llm/sums.py), since the model adds up
        # wrongly and adds up all the same; she is given all of the workbook, and is not asked without it first.
        # (asked as the documents write what was heard a sound off: "the jet son boards" are their "Jetson")
        workbook, worked_out = self._worked_out(self.as_written if self.as_heard and found else prompt, found)
        if worked_out:
            conversations = self._conversations()
            found = workbook + [passage for passage in found if passage not in workbook and passage.file not in conversations]
            self.not_sure = ""
        # Asked what else there is right after she said that there is nothing else, she says so again, at once
        her_last = next((turn["content"] for turn in reversed(turn_history) if turn["role"] == "assistant"), "")
        if ONLY_WHAT_IS_NEW is not None and SAYS_NOTHING_ELSE.search(her_last) and len(prompt.split()) <= 4 and ASKS_WHAT_ELSE.search(prompt):
            print("[llm_engine] She has just said that there is nothing else, and says it again")
            self._gives([])
            if given is not None:
                given([])
            yield NOTHING_ELSE
            self._exchanged(prompt, NOTHING_ELSE, [])
            return
        # (what was said of it in an earlier conversation does not take the section's place, unless it is asked for:
        # the second time he talked his contract through, the clause was not given for "Anything else?", and the invoices were)
        section = [] if worked_out or of_earlier and asks_back(prompt, earlier) else self._the_section(prompt, earlier, found)
        go_on = GO_ON_NOTE
        goes_further = bool(GOES_FURTHER and turn_history and tells_her_to_go_on(prompt))
        if section:
            found, self.not_sure, self.thinks_with = section, "", False
            of_earlier, self.of_earlier = "", 0
        elif goes_further:
            self.not_sure, self.thinks_with = "", False
            further, go_on = ([], GO_ON_NOTE) if worked_out else self._further(prompt, turn_history)
            if further:
                found = further
                of_earlier, self.of_earlier = "", 0
        elif ASKS_WHAT_ELSE_IT_SAYS.search(prompt) and WHAT_ELSE_ON_IT.search(prompt) and ASKS_WHAT_ELSE.search(prompt):
            found = self._of_the_one_document(found)
        # What he told her of himself that bears on it (llm/told.py), unless he is ending the conversation.
        of_himself = "" if ends_the_conversation(prompt) or only_thanks(prompt) else told.about_text(prompt, earlier[-1] if earlier and POINTS_BACK.search(prompt) else "")
        limits = [] if ends_the_conversation(prompt) or only_thanks(prompt) else told.limits(prompt)
        if of_himself == NOTHING_KNOWN and self.of_earlier:
            of_himself = ""             # "What did I tell you about ...?": she has it, of an earlier conversation
        # how many things and how many limits, for the simulation's report
        self.of_himself, self.of_his_limits = of_himself.count("\n- "), len(limits)
        if of_himself or limits:
            print(f"[llm_engine] What the user told her of himself: {self.of_himself} thing(s) and "
                  f"{self.of_his_limits} limit(s) are given")
        # What the search is not sure of is not read yet: she is asked without it, and it is read when
        # she begins as one who does not know (SURE_FROM, at the top of this file).
        if of_earlier == EARLIER_NOTHING and (of_himself or limits or found):
            of_earlier = ""             # he told her of it himself, or the documents have it: that is what she has of it
        not_sure = "" if of_himself or limits or of_earlier else self.not_sure
        self._read_for = [was for was in self._read_for if was in earlier]     # of this conversation
        if not_sure:
            shown = turn_history if self.thinks_with and THINKS_SEES_ALL else self._not_shown(turn_history)
            left_out = (len(turn_history) - len(shown)) // 2
            print(f"[llm_engine] Not sure of them ({not_sure}): she is asked without them first"
                  + (f", and without {left_out} answer(s) that were read from the documents" if left_out else ""))
            began, gave_up, answers, without = time.monotonic(), [], False, []

            def she_does_not_know(written: str) -> bool:
                if DOES_NOT_KNOW.search(written):
                    gave_up.append(written)
                return bool(gave_up)

            # ... and nothing is given her now: whoever waits is told so before she reads, and again when
            # she does not know and they are read
            if given is not None:
                given([])
            for sentence in self._writes(_build_messages("", shown, prompt, thinks=self.thinks_with, first_without=True), abort_event, timing, asked,
                                         she_does_not_know, keeps=len(shown) == len(turn_history)):
                if not answers:
                    answers = True
                    timing["first_without"] = "answered"
                    print("[llm_engine] She answers without them")
                    self._gives([])
                without.append(sentence)
                yield sentence
            if not gave_up:
                if not answers:         # called off, or nothing was written
                    self._gives([])
                else:
                    self._was_answered(prompt, "", [])
                    self._exchanged(prompt, " ".join(without), [])
                return
            timing.update(first_without="did not know", first_without_s=time.monotonic() - began)
            print(f"[llm_engine] Without them she does not know ({timing['first_without_s']:.2f} s): they are read now")
        # ... and the sum of the totals in them, worked out by the code (llm/sums.py), since the model adds
        # up wrongly and adds up all the same: of the document the best passage is of, and only when all
        # of that document is among them (of three sheets of four, the sum would be of those three)
        of_documents = [passage for passage in found
                        if passage.heading not in (about.LIST_HEADING, about.ABOUT_HEADING, about.WHOLE_HEADING)]
        of_the_first = [passage for passage in of_documents if passage.file == of_documents[0].file]
        if worked_out:
            print(f"[llm_engine] What it asks of a workbook was worked out for her, of all its {len(workbook)} passage(s)")
        elif SUMS_ARE_WORKED_OUT and of_the_first and len(of_the_first) == self._search.how_many_of(of_the_first[0].file):
            worked_out = sums.line(of_the_first)
            if worked_out:
                print(f"[llm_engine] The sum of {len(sums.totals(of_the_first))} totals in them was worked out for her")
            rows = sums.of_rows(self.as_written if self.as_heard else prompt, of_the_first)
            if rows:
                worked_out = f"{worked_out} {rows}".strip()
                print("[llm_engine] The sum of the rows it asks how much of was worked out for her, each named")
        counted = self._counted(found, prompt)
        if counted:
            print(f"[llm_engine] What was counted of {counted.count(chr(10)) + 1} conversation(s) is given with them")
        no_such_time = not_of_that_time(prompt, of_documents)
        if no_such_time:
            print("[llm_engine] She was told that the passages do not name the time that was asked about")
        # ... and to start broad, when a summary of them is asked for and they have the time
        # ... or, asked what one document is about, given its passages alone and told to say what it is and what it says
        its = its_own(prompt, list(dict.fromkeys(passage.file for passage in of_documents))) \
            if WHAT_IT_SAYS is not None and WHAT_IT_IS_ABOUT.search(prompt) and not self.thinks_with \
            and not any(passage.heading == about.WHOLE_HEADING for passage in found) else []
        if its:
            found = [passage for passage in found if passage.file in its]
            of_documents = [passage for passage in of_documents if passage.file in its]
            print(f"[llm_engine] Given the passages of {len(its)} file(s) alone ({len(found)}), and told what to say of the document")
        copied, copied_of = frozenset(), 0
        if its and SETS_OUT is not None:
            found, copied, copied_of = self._search.in_its_own_words(its, prompt, found)
            if copied:
                of_documents = list(found)
                print(f"[llm_engine] What it copies out of {copied_of} other document(s) is left out: {len(found)} passage(s) have words of its own")
        common = (lambda sentence: self._search.is_common(sentence) or said_as(sentence) in copied
                  or self._search.tells_its_reader(sentence)) if its else None
        broad = START_BROAD if START_BROAD is not None and not its and of_documents and not no_such_time and OVERVIEW.search(prompt) \
            and not (HALF_PASSAGES and two_halves(prompt)) else ""
        if broad:
            print("[llm_engine] She was told to start broad")
        # ... and to take them record by record, when it asks what they establish and they are of several
        by_record = RECORD_BY_RECORD if (RECORD_BY_RECORD is not None and not broad and not self.thinks_with
                                         and len({passage.file for passage in of_documents}) > 1
                                         and asks_what_they_establish(prompt, self._search.files())) else ""
        account = False
        if its:
            by_record = (SETS_OUT.format(count=copied_of) + "\n\n" if copied else "") + WHAT_IT_SAYS
            account = any(self._search.is_an_account(file) for file in its)
            if ACCOUNT_IS_SAID is not None and account:
                by_record += "\n\n" + ACCOUNT_IS_SAID
                print("[llm_engine] She was told that it is what somebody said")
        elif by_record:
            print("[llm_engine] She was told to take them record by record")
        # ... or, asked yes or no of what several of them bear on, what points the other way and what would settle it
        elif OTHER_SIDE is not None and not broad and not self.thinks_with and len({passage.file for passage in of_documents}) > 1 \
                and YES_OR_NO.search(prompt):
            by_record = OTHER_SIDE
            print("[llm_engine] She was told to say what points the other way")
        if SIDE_BY_SIDE is not None and not its and not broad and not self.thinks_with and two_halves(prompt) \
                and len({passage.file for passage in of_documents}) > 1:
            by_record = SIDE_BY_SIDE
            print("[llm_engine] She was told to set the two side by side")
        if by_record and not its and LOOK_BEFORE_MISSING is not None:
            by_record += "\n\n" + LOOK_BEFORE_MISSING
        # ... or to explain an idea again, from what she knows; not figures of a workbook, of which she then worked out a sum
        # without the tax that the sheet does not have; nor a term she has just stated (the test puck, 1 January)
        spoken_of = self._thread.subject.files if self._thread.subject is not None else [passage.file for passage in of_documents[:1]]
        explains_again = EXPLAIN_AGAIN if (EXPLAIN_AGAIN and of_documents and not section and not broad and not goes_further
                                           and turn_history and not any(WORKBOOK.search(file) for file in spoken_of)
                                           and not states_a_term(turn_history[-1]["content"])
                                           and wants_it_explained_again(prompt)) else ""
        if explains_again:
            by_record = ""
            print("[llm_engine] She was told to explain it again from what she knows, with an example of her own")
        # ... and to say only what is new, when it asks for anything besides what she has said
        only_new = (self._what_else_it_says(earlier) if ASKS_WHAT_ELSE_IT_SAYS.search(prompt)
                    else WHAT_ELSE_OF_IT if section and WHAT_ELSE_OF_IT and not any(ASKS_WHAT_ELSE.search(one) for one in earlier)
                    else ONLY_WHAT_IS_NEW) if (ONLY_WHAT_IS_NEW is not None and of_documents and not broad and not explains_again and ASKS_WHAT_ELSE.search(prompt)
                                        and any(turn["role"] == "assistant" for turn in turn_history)) else ""
        if only_new:
            print("[llm_engine] She was told to say only what she has not said yet, or that there is nothing else")
        its_month = that_month_without_its_year(prompt, of_documents)
        if its_month:
            print("[llm_engine] She was told that the passages name the month that was asked about, without its year")
        # ... and the question is then said again with the month alone: "(December)", not "(December 2026)"
        # ... and she is asked it as the documents write what was heard a sound off of them, which is what was
        # searched for: told only that it may have been heard wrongly, she said "white pepper" was not found
        asked_as = self.as_written if self.as_heard else prompt
        again = with_its_times_named(asked_as)
        if its_month:
            again = asked_as + re.sub(r"\b([A-Z][a-z]+) \d{4}\b", r"\1", again[len(asked_as):])

        # ... and what was searched for as the documents write it, which she is told so that she does not
        # look for "white pepper" in what was found for "Whitepaper"
        heard = "\n".join(part for part in [heard_wrongly(self.named)] + [HEARD_AS.format(heard=one, name=other)
                                                                           for one, other in self.as_heard
                                                                           if not only_spaced(one, other)] if part) if found else ""
        if heard:
            print("[llm_engine] She was told that a name may have been heard wrongly")

        def with_the(passages: list[Found]) -> tuple:
            """The prompt with these of the passages, with which days their dates are, which names in
            them are what was asked for, and where her last answer was read from among them; and how
            many dates and names, and whether, she is told so."""
            own = [passage for passage in passages if passage in of_documents]
            days = self._search.days_of(own) if DAYS_ARE is not None else []
            days_are = DAYS_ARE.format(days="; ".join(f'in {file}, "{written}" is {day}' for file, written, day in days)) if days else ""
            names = self._search.written_as(own, self.named) if NAMES_ARE is not None and self.named else []
            names_are = NAMES_ARE.format(names="; ".join(f'"{written}" {"is" if same else "may be"} {name}'
                                                         for written, name, same in names)) if names else ""
            goes_on_from = "" if explains_again else self._goes_on_from(prompt, own)
            yours = you_are(prompt, own, state.active_user_name)
            judge = JUDGE_NOTE.format(file=self.judging) if JUDGE_NOTE and self.judging else ""
            with_tax = WITH_TAX if WITH_TAX and any(BEFORE_TAX.search(passage.text) for passage in own) else ""
            # The model used a prospectus's prices to put units on unrelated purchases.
            currency = ""
            if ASKS_CURRENCY.search(asked_as) and any(WORKBOOK.search(p.file) for p in passages):
                currency = CURRENCY_SOURCE
            elif workbook and any(p.file != workbook[0].file and sums.mentions_currency(p.text) for p in own):
                currency = CURRENCY_SOURCE
            return _build_messages("\n\n".join(part for part in (of_earlier, _as_passages(passages, common), days_are, names_are, yours, with_tax,
                                                                 heard, worked_out, currency, counted, broad, no_such_time, its_month,
                                                                 go_on if goes_further and passages else "",
                                                                 goes_on_from, judge, by_record, (CLAUSE_NOTE_AFTER if only_new else CLAUSE_NOTE.replace("{thoughts}", CLAUSE_THOUGHTS if ASKS_HER_THOUGHTS.search(prompt) else "")) if section else "", only_new, explains_again) if part),
                                   turn_history, asked_as, of_himself, again, self.thinks_with), len(days), len(names), bool(goes_on_from), bool(yours)

        # ... as many of them as the model has room for beside its answer: the last ones are left out
        (messages, days_told, names_told, goes_on_from, yours_told), found = self._that_fit(found, with_the)
        of_documents = [passage for passage in of_documents if passage in found]
        if days_told:
            print(f"[llm_engine] She was told which day {days_told} date(s) in them are")
        if names_told:
            print(f"[llm_engine] She was told of {names_told} name(s) in them that are, or may be, what was asked for")
        if goes_on_from:
            print("[llm_engine] She was told where her last answer was read from")
        if WITH_TAX and any(BEFORE_TAX.search(passage.text) for passage in of_documents):
            print("[llm_engine] She was told that what a thing cost in a table is its total, with tax")
        if yours_told:          # (not which: the name is the user's own, and is in no log)
            print("[llm_engine] She was told how they write the user's name")
        if self._gives(found):
            self._read_for.append(prompt)
        if given is not None:
            given(found or ([of_himself] if of_himself or limits else []))
        print(f"[llm_engine] Replying: {len(turn_history)//2} turn(s) of history")

        written = []
        its_text = " ".join(passage.text for passage in found) if its else ""
        writes = self._writes(messages, abort_event, timing, asked)
        hers = [part for turn in turn_history if turn["role"] == "assistant" for part in {*in_parts(turn["content"]),
                                                                                                          *re.split(r"(?<=[.!?])\s+", turn["content"])}] if only_new else []
        # (the first time he asks for more, what she has said is left out and she goes on; after that it ends the answer)
        goes_on, left_out = bool(hers) and not any(ASKS_WHAT_ELSE.search(one) for one in earlier), False
        its_rest = False            # the sentence that is left out was given as far as a comma: its rest goes with it
        for sentence in writes:
            if its_rest or left_out and GOES_ON_FROM_THE_LAST.match(sentence):
                its_rest = its_rest and sentence.endswith((",", ";", ":"))
                continue            # it says more of the sentence that was left out
            # (the rest of a sentence of which the first part is said is said too: she does not stop in the middle of one)
            in_the_middle = bool(written) and written[-1].endswith((",", ";", ":"))
            if its and not in_the_middle and says_nothing_of_it(sentence):
                print("[llm_engine] A sentence that says nothing in it is disputed or missing, or speaks of the other records, is left out")
                its_rest = sentence.endswith((",", ";", ":"))
                continue
            if hers and not in_the_middle and (self._search.said_before(sentence, hers, *SAID_AGAIN) or SAYS_NOTHING_ELSE.search(sentence)):
                if goes_on and not SAYS_NOTHING_ELSE.search(sentence):
                    print("[llm_engine] A sentence that she has said before is left out")
                    left_out, its_rest = True, sentence.endswith((",", ";", ":"))
                    continue
                writes.close()
                print("[llm_engine] What she has said before is not said again" + ("" if written else ", and there is nothing else"))
                if not written:
                    written.append(NOTHING_ELSE)
                    yield NOTHING_ELSE
                break
            if its and account and not in_the_middle:
                held = held_to_the_answer(sentence, its_text)
                if held == "":
                    print("[llm_engine] A sentence of an account that nothing in it bears out is left out")
                    continue
                if held:
                    print("[llm_engine] A sentence of an account is said as the account has it")
                    sentence = held
            if its and not in_the_middle:
                counted = without_counts_not_in(sentence, its_text)
                if counted != sentence:
                    print("[llm_engine] A count that the passages do not have is left out of a sentence")
                    sentence = counted
            written.append(sentence)
            left_out = False
            yield sentence
        if left_out and not written:
            written.append(NOTHING_ELSE)
            yield NOTHING_ELSE
        if written:
            # ... and what was answered from a document's map is about that document, as what was read from its
            # passages is: on the Orin NX on 20 December "Does it mention who's the CEO in that paper?", asked after
            # a summary of an investor paper made from its map, was searched for by itself, as after an aside,
            # given none of that paper's page of founders, and answered that the paper does not say
            maps = [passage for passage in found if passage.heading == about.WHOLE_HEADING]
            self._was_answered(prompt, " ".join(written), of_documents or maps)
            self._exchanged(prompt, " ".join(written), of_documents)
        self._embeds_talk()

    # ----- Earlier conversations (RECALLED, at the top of this file) -----

    def _exchanged(self, said: str, answer: str, given: list[Found]) -> None:
        """`said` was answered with `answer`, which was given the passages `given`: noted, to be
        put away when the conversation has ended."""
        if RECALLED is None or not keeps_what_is_said() or not answer.strip():
            return
        with self._talk_lock:
            self._talk.append(Exchange(time.strftime("%Y-%m-%dT%H:%M:%S", _local()), said, answer,
                                       tuple(passage.id for passage in given if passage.id)))

    def put_away(self, findable: bool = False) -> int:
        """The conversation has ended: what was asked and answered in it is put away, word for
        word (ingest/memory/keep.py). How many exchanges that was. `findable`: they are given
        their vectors at once (when she is put to sleep or the power is to go; otherwise that is
        done when the next answer has been written, so that nobody waits for it). Whatever goes
        wrong, nothing is said of it but in the log, and nothing of what was said is written there."""
        self._let_the_turns_go()
        with self._talk_lock:
            exchanges, self._talk = self._talk, []
        if not exchanges or self._search is None or RECALLED is None or not keeps_what_is_said():
            return 0
        try:
            kept = self._search.put_away(exchanges)
        except Exception as error:
            print(f"[llm_engine] The conversation that ended was not put away: {type(error).__name__}")
            return 0
        self._talk_waits = True
        print(f"[llm_engine] The conversation that ended is put away: {kept} exchange(s)")
        if findable:
            self._embeds_talk()
        return kept

    def _embeds_talk(self) -> None:
        """The exchanges that were put away since are given their vectors."""
        if not self._talk_waits or self._search is None:
            return
        self._talk_waits = False
        try:
            began = time.monotonic()
            embedded = self._search.embed_talk()
            print(f"[llm_engine] {embedded} exchange(s) that were put away can be found from here ({time.monotonic() - began:.2f} s)")
        except Exception as error:
            self._talk_waits = True
            print(f"[llm_engine] What was put away was not made findable: {type(error).__name__}")

    def forget_said(self, what: Optional[str] = None) -> int:
        """The user had her forget `what`, or, with none, everything: the conversation that is
        going on is not put away, and of those that were, the exchanges that speak of it are
        forgotten (every one). How many went."""
        self._let_the_turns_go()
        with self._talk_lock:
            self._talk = []
        if self._search is None or RECALLED is None:
            return 0
        try:
            return self._search.forget_talk(what)
        except Exception as error:
            print(f"[llm_engine] What was put away was not forgotten: {type(error).__name__}")
            return 0

    def _recalls(self, said: str, earlier: list[str], found: list[Found]) -> tuple:
        """What `said` is given of earlier conversations: (the note that has it, the passages of
        the documents that were read then and are not among `found`, whether it is given that in
        place of `found`); ("", [], False) for what is given nothing. The top of this file says
        which (RECALLED)."""
        self.of_earlier = 0
        if RECALLED is None or self._search is None or ends_the_conversation(said) or only_thanks(said):
            return "", [], False
        back = asks_back(said, earlier)
        try:
            if back:
                self._embeds_talk()
                sought = asked_back_for(said)
                exchanges = (self._search.recalled(sought, RECALLED, RECALL_FROM) if sought
                             else self._search.last_said(RECALLED))
                if not exchanges and sought and self._search.last_said(1):
                    print("[llm_engine] Of earlier conversations it asks for something, and none that was put away is close to it")
                    return EARLIER_NOTHING, [], False
            else:
                exchanges = self._search.recalled(said, RECALLED, RECALL_NEAR, apart=True)
            if not exchanges:
                return "", [], False
            exchanges = sorted(exchanges, key=lambda one: one.id)       # as they were said
            instead = back and not sought
            read_then = self._search.read_then(said, [passage for one in exchanges for passage in one.given], found,
                                               RECALLED_PASSAGES) if back and not instead else []
        except Exception as error:
            print(f"[llm_engine] Nothing of earlier conversations is given: {type(error).__name__}")
            return "", [], False
        self.of_earlier = len(exchanges)
        print(f"[llm_engine] Of earlier conversations she is given {len(exchanges)} exchange(s)"
              + (", which were asked for" if back else ", which are close to it")
              + (f", and {len(read_then)} passage(s) that were read then" if read_then else "")
              + (", and nothing of the documents" if instead else ""))
        return EARLIER_ARE.format(exchanges="\n".join(as_said_then(one) for one in exchanges)), read_then, instead

    def _further(self, said: str, turn_history: list) -> tuple:
        """The passages `said`, which tells her to go on, is given of the one document the conversation is about, and the
        note that comes with them: those closest to the next thing she named (GO_ON_TO), the best for each of them when he
        asks for more detail before any was taken up (MORE_DETAIL), or else those closest to her last two answers, without
        those her answers rested on when she was told to go on before (GO_ON_NOTE). None when it is about no document, or
        several, or something else was spoken of since."""
        subject = self._thread.subject if FOLLOWS_THE_SUBJECT else None
        files = tuple(file for file in subject.files if file != about.LIST_FILE) if subject is not None and not self._thread.aside else ()
        if len(files) != 1:
            return [], GO_ON_NOTE

        def closest(to: str, most: int) -> list:
            return self._search.of_a_side(to, files, False, [], most)

        turns = [(turn_history[at]["content"], turn_history[at + 1]["content"]) for at in range(0, len(turn_history) - 1, 2)]
        told: list = []             # what he told her to go on with, since the answer that named the things
        while turns and tells_her_to_go_on(turns[-1][0]):
            told.append(turns.pop()[0])
        detail = wants_it_in_more_detail(said)
        named = named_in_order(turns[-1][1]) if GO_ON_TO is not None and turns else []
        taken_up = sum(not wants_it_in_more_detail(one) for one in told)
        at = taken_up - 1 if detail else taken_up
        found: list = []
        if named and at < 0:
            for thing in named[:GOES_FURTHER]:
                found += [passage for passage in closest(thing, 1) if passage not in found]
            note, what = MORE_DETAIL, "the best for each thing she named"
        elif named and at < len(named):
            found, note, what = closest(named[at], GOES_FURTHER - 2), GO_ON_TO.format(thing=named[at]), f"thing {at + 1} of the {len(named)} she named"
        if not found:
            if not told:
                self._gone_through = set()
            else:
                self._gone_through |= set(subject.passages)
            gone = set() if detail else self._gone_through
            hers = [turn["content"] for turn in turn_history if turn["role"] == "assistant"][-2:]
            near = [[passage for passage in closest(answer, GOES_FURTHER + len(gone)) if passage.id not in gone] for answer in reversed(hers)]
            for place in range(GOES_FURTHER):
                for some in near:
                    if place < len(some) and some[place] not in found:
                        found.append(some[place])
            found, note, what = found[:GOES_FURTHER], GO_ON_NOTE, "the closest to what she said last"
        if found:           # (not what the thing is: it is of his document)
            print(f"[llm_engine] She is told to go on: {len(found)} passage(s) of the document the conversation is about, {what}")
        return found, note

    def _the_section(self, said: str, earlier: list, found: list[Found]) -> list[Found]:
        """All of the section `said` names by its title, or, when it asks what else there is or for advice on it, of the one
        the last answer was given; else [] (SECTION_UP_TO)."""
        before, self._section = self._section, None
        if not SECTION_UP_TO:
            return []
        files = list(dict.fromkeys(passage.file for passage in found))
        its = self._search.section_named(said, files)
        # (or what he should do about it: "What should I ask them to change?", asked after the clause was explained, is a
        # thing to think through with him, was given nothing of the documents, and got terms that no contract has)
        if its is None and before and earlier and earlier[-1] == before[2] and (
                ASKS_WHAT_ELSE.search(said) or (self.asks_advice or self.thinks_with) and POINTS_BACK.search(A_TIME.sub(" ", said))):
            its = before[:2]
        passages = self._search.all_under(*its, said) if its else []
        if not 0 < len(passages) <= SECTION_UP_TO:
            return []
        self._section = (*its, said)
        print(f"[llm_engine] It is about one section of a document: she is given all of it, {len(passages)} passage(s), and nothing else")
        return passages

    @staticmethod
    def _what_else_it_says(earlier: list) -> str:
        """WHAT_ELSE_IT_SAYS; with its word for there being nothing more once he has asked what else before."""
        before = any(ASKS_WHAT_ELSE.search(one) for one in earlier)
        return WHAT_ELSE_IT_SAYS.format(nothing=NOTHING_MORE_OF_IT if before else "").replace(" ]", "]")

    def _of_the_one_document(self, found: list[Found]) -> list[Found]:
        """The passages of `found` that are of the one document the last answer was read from; all of
        them when it was read from several or from none, or none of them is of it (WHAT_ELSE_ON_IT)."""
        subject = self._thread.subject
        if subject is None or self._thread.aside or len(set(subject.files)) != 1:
            return found
        its = [passage for passage in found if passage.file in subject.files]
        if not its or len(its) == len(found):
            return found
        print(f"[llm_engine] It asks what else is on the document of the last answer: {len(its)} passage(s) of it, and nothing else")
        return its

    def _that_fit(self, found: list[Found], with_the: Callable[[list], tuple]) -> tuple:
        """The prompt `with_the` makes of the passages `found`, and those of them it was made with:
        all of them when the model has room for the prompt and its answer (N_CTX, MAX_TOKENS), and
        otherwise without the last ones, one fewer at a time until it has; never without the
        first. Until 19 December nothing looked: llama.cpp refuses a prompt of N_CTX tokens and
        more, and she said nothing ("How many messages is that in all?", given the whole of a
        long conversation's map on 18 December); a prompt just under it left the answer the few
        tokens that remained, and it was cut. Which passages are found, and their order, is the
        search's and is not changed here."""
        made, room = with_the(found), N_CTX - MAX_TOKENS
        tokens = self._tokens_of(made[0])
        if tokens is None or tokens < room or not found:
            return made, found
        at_first, kept = tokens, len(found)
        while tokens >= room and kept > 1:
            kept -= 1
            made = with_the(found[:kept])
            tokens = self._tokens_of(made[0])
        print(f"[llm_engine] The prompt would be {at_first} tokens, and {room} leave room for her answer: the last "
              f"{len(found) - kept} of the {len(found)} passage(s) are left out, and it is {tokens}"
              + ("" if tokens < room else ", which is still too long: nothing more can be left out"))
        return made, found[:kept]

    def _tokens_of(self, messages: list) -> Optional[int]:
        """How many tokens the model reads for `messages`, as llama-cpp-python makes its prompt of
        them; None when that cannot be told (no model that says, or it fails)."""
        tokenize = getattr(self._llm, "tokenize", None)
        if tokenize is None:
            return None
        try:
            if self._formatter is not None:
                made = self._formatter(messages=messages)
                return len(tokenize(made.prompt.encode("utf-8"), add_bos=not made.added_special, special=True))
            # a file with no template of its own is given its chat as ChatML ("qwen")
            chat = "".join(f"<|im_start|>{turn['role']}\n{turn['content']}<|im_end|>\n" for turn in messages)
            return len(tokenize(f"{chat}<|im_start|>assistant\n".encode("utf-8"), add_bos=False, special=True))
        except Exception as e:
            print(f"[llm_engine] The prompt's tokens were not counted, and it is given as it is: {e}")
            return None

    def _was_answered(self, said: str, answer: str, given: list[Found]) -> None:
        """`said` has been answered with `answer`, which was given the passages `given` of the
        documents: the conversation is about what the answer rests on from here
        (ingest/memory/thread.py). One that says it was not found rests on nothing; what was
        answered with nothing of the documents is an aside when it asked for something, and
        nothing to the conversation when it was a remark."""
        if not FOLLOWS_THE_SUBJECT:
            return
        if given:
            found = not DOES_NOT_KNOW.search(answer)
            rested = rests_on(answer, said, given, self._search.close_to(answer, given)) if found else []
            self._thread.read(said, rested)
            if rested:
                print(f"[llm_engine] The conversation is about {len(self._thread.subject.files)} document(s) from here: "
                      f"the answer rests on passage(s) {', '.join(str(passage.id) for passage in rested if passage.id) or 'of its map'}")
        elif self.thinks_with and THINKING_KEEPS_THE_SUBJECT:
            pass
        elif (ASKS is None or ASKS.search(said) or REQUEST.search(said)) and not ends_the_conversation(said):
            self._thread.apart(said)

    def _goes_on_from(self, said: str, given: list[Found]) -> str:
        """The line that tells her where her last answer was read from (GOES_ON_FROM), or "": when
        `said` points back, was not asked after an aside, and is given something of that document
        among `given`."""
        subject = self._thread.subject
        if not SUBJECT_IS_SAID or subject is None or self._thread.aside or not POINTS_BACK.search(A_TIME.sub(" ", said)):
            return ""
        rested = [passage for passage in given if passage.id in subject.passages] or \
                 [passage for passage in given if passage.file in subject.files][:1]
        places = list(dict.fromkeys(f"{passage.file}, {passage.heading}" if passage.heading else passage.file
                                    for passage in rested))
        return GOES_ON_FROM.format(place=" and ".join(places)) if places else ""

    def _not_shown(self, turn_history: list) -> list:
        """The conversation so far as she is shown it when she is asked without the passages: without
        what was answered from the documents. With four such answers before her and nothing of the
        documents, the 7B took them for things she knows and made the next one up: asked for an
        electrician's number, whose name was misspelt so that the search was not sure, a number that
        is nowhere, in three runs of three; without those four she said she did not find it, and the
        passages were read. What she said without the documents stays, so that what goes on from it
        is understood. When she does not know, she is asked again with the conversation whole."""
        shown, left_out = [], False
        for turn in turn_history:
            if turn["role"] == "user":
                left_out = turn["content"] in self._read_for
            if not left_out:
                shown.append(turn)
        return shown

    def _gives(self, found: list) -> list:
        """It is settled what the model is given of the documents for the reply being made: `found`,
        which is nothing when she answers without them. Kept in `gave`, and whoever measures looks
        at this call (tools/simulate)."""
        self.gave = found
        return found

    def _writes(self, messages: list, abort_event: Optional[threading.Event], timing: dict, asked: float,
                gives_up: Optional[Callable[[str], bool]] = None, keeps: bool = True) -> Iterator[str]:
        """What the model writes for `messages`, one sentence at a time (a long first sentence in two
        parts), and how it went in `timing`, counted from `asked`. Until something of it has been
        given, `gives_up` is asked after every token with all that is written so far: when it
        says yes the model is stopped, and nothing is given. `keeps`: the turns in `messages` are
        the conversation as it is, and the state after them is kept (not when some are left out)."""
        text, cut, begun = "", False, False         # begun: something of the reply has been given
        first = last = None                         # when the model wrote its first token and its latest
        tokens = 0
        files = self._search.files() if hasattr(self._search, "files") else []
        messages = as_shown(messages, shown_as(files))
        with gpu_lock:
            self._put_the_conversation_back(messages, keeps)
            chunks = self._llm.create_chat_completion(
                messages=messages,
                max_tokens=MAX_TOKENS,
                temperature=TEMPERATURE,
                top_p=TOP_P,
                stream=True,
            )
            for chunk in chunks:
                if abort_event is not None and abort_event.is_set():
                    print("[llm_engine] Aborted during generation")
                    return
                choice = chunk["choices"][0]
                if choice["delta"].get("content"):
                    last = time.monotonic()
                    tokens += 1
                    if first is None:
                        first = last
                        timing.update(first_token_s=first - asked,
                                      prompt_tokens=max(getattr(self._llm, "n_tokens", 0) - 1, 0))
                    timing.update(tokens=tokens, written_s=last - first)
                text += choice["delta"].get("content") or ""
                if gives_up is not None and not begun and gives_up(text):
                    chunks.close()          # the model stops here, and not when the stream is tidied away
                    return
                cut = choice["finish_reason"] == "length"
                while (end := _next_to_give(text, begun)) is not None:
                    sentence, text = text[:end].strip(), text[end:]
                    if sentence and begun and LATE_NOT_FOUND is not None and LATE_NOT_FOUND.match(sentence):
                        print("[llm_engine] A sentence that only says it was not found, after the answer, is left out")
                    elif sentence:
                        yield sentence if begun else _with_a_capital(sentence)
                        begun = True
        if first is not None:
            # Where the wait went: the search, the prompt being read (to the first token), the writing.
            print(f"[llm_engine] Reply: the search {timing['search_s']:.2f} s, the prompt's "
                  f"{timing['prompt_tokens']} tokens read in {first - asked - timing['search_s']:.2f} s, "
                  f"{tokens} tokens written in {last - first:.2f} s")
        if cut:
            print(f"[llm_engine] The reply reached {MAX_TOKENS} tokens; not spoken: {text.strip()!r}")
        elif text.strip() and begun and LATE_NOT_FOUND is not None and LATE_NOT_FOUND.match(text.strip()):
            print("[llm_engine] A sentence that only says it was not found, after the answer, is left out")
        elif text.strip():
            yield text.strip() if begun else _with_a_capital(text.strip())

    def chat_direct(
        self,
        system: str,
        user: str,
        max_tokens: int = 100,
        temperature: float = 0.8,
        examples: tuple = (),
        again: bool = True,
        until=None,
        thinking: int = 0,
        refused=None,
    ) -> str:
        """One reply, whole, to a prompt of the caller's own: no instructions,
        no passages, no history. For the lines the boot conversation and the
        household greetings make up, and for the keeping of what the user
        told her (llm/keeps.py), which shows it `examples`: (said, answer)
        pairs, given as turns before `user`, and asks several things in a
        row: with `again` false the instructions are not read again after
        this one, and the caller says when it is done (instructions_again).
        `until()` is asked after every token, and what is written is given
        back as it stands once it says yes: the keeping gives the model up
        so when a question has come, which would else wait for all it has
        to write (seconds, on a board).
        With `thinking` the model thinks first, as far as that many tokens,
        and only what it writes after is given back: for the summary report,
        written by night with nobody waiting (llm/digest_writer.py). Only for
        a model given its chat as its own file says; else it is not asked to.
        "" if the model is not loaded or fails. A prompt that leaves no room
        for its answer in the context is not asked, and that is "" as well:
        `refused(tokens over)` is then called, so that a caller can tell it
        from an answer of nothing (the summary report of 108 documents, 30
        December, was 1,441 tokens over at its first call and ended as "she
        could not tell what to look into").
        """
        if not self._loaded or self._llm is None:
            return ""
        messages = [
            {"role": "system", "content": system},
            *(turn for said, answer in examples
              for turn in ({"role": "user", "content": said}, {"role": "assistant", "content": answer})),
            {"role": "user", "content": user},
        ]
        with self._direct_lock:
            self._direct += 1
        try:
            with gpu_lock:
                if thinking and self._formatter is not None:
                    return self._thought(messages, max_tokens, temperature, until, thinking, refused)
                if until is not None:
                    text = ""
                    for chunk in self._llm.create_chat_completion(messages=messages, max_tokens=max_tokens,
                                                                  temperature=temperature, top_p=TOP_P, stream=True):
                        text += chunk["choices"][0]["delta"].get("content") or ""
                        if until():
                            break
                    return text.strip()
                resp = self._llm.create_chat_completion(
                    messages=messages,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    top_p=TOP_P,
                    stream=False,
                )
        except Exception as e:
            print(f"[llm_engine] chat_direct error: {e}")
            over = _TOO_LONG.search(str(e))         # llama-cpp-python's own refusal, of a prompt given as a chat
            if over and refused is not None:
                refused(max(1, int(over.group(1)) - int(over.group(2))))
            return ""
        finally:
            if again:
                self._instructions_again()
        try:
            return resp["choices"][0]["message"]["content"].strip()
        except Exception:
            return ""

    def _thought(self, messages: list, max_tokens: int, temperature: float, until, thinking: int, refused=None) -> str:
        """chat_direct with the model thinking first (Qwen3.5's own way: the prompt ends in an open
        <think>). It thinks as far as `thinking` tokens, or as far as the context leaves room for
        after the answer's `max_tokens`, and with too little room for that it does not think. A
        thought that has not ended so is ended for it, and the model told to answer from it.
        With the GPU held."""
        closed = self._formatter(messages=messages).prompt
        if not closed.endswith(_THOUGHT_NOTHING):
            closed = closed.removesuffix("<think>\n") + _THOUGHT_NOTHING
        room = N_CTX - len(self._llm.tokenize(closed.encode(), special=True)) - max_tokens - 48
        if room < 0:
            print(f"[llm_engine] chat_direct: a prompt that leaves no room for its answer is not asked ({-room} tokens over)")
            if refused is not None:
                refused(-room)
            return ""

        def written(prompt: str, most: int, stop: list) -> tuple:
            text, ended = "", False
            for chunk in self._llm.create_completion(prompt, max_tokens=most, temperature=temperature, top_p=TOP_P,
                                                     stop=stop, stream=True):
                text += chunk["choices"][0].get("text") or ""
                ended = chunk["choices"][0].get("finish_reason") == "stop"
                if until is not None and until():
                    return text, None
            return text, ended

        thinking = min(thinking, room)
        if thinking >= _THINKS_AT_LEAST:
            prompt = closed[: -len(_THOUGHT_NOTHING)] + "<think>\n"
            thought, ended = written(prompt, thinking, ["</think>", "<|im_end|>"])
            if ended is None:
                return ""
            closed = prompt + (thought if ended else at_a_whole_line(thought) + _OUT_OF_THOUGHT) + "\n</think>\n\n"
        answer, ended = written(closed, max_tokens, ["<|im_end|>"])
        return "" if ended is None else answer.rsplit("</think>", 1)[-1].strip()

    def _read_the_instructions(self) -> None:
        """Have the model read the instructions, which every question's
        prompt begins with. llama.cpp reads a prompt on from where it differs
        from the last one, so the next question does not wait for them."""
        with gpu_lock:
            self._llm.create_chat_completion(messages=_build_messages("", [], "Hello."), max_tokens=1)

    def _keep_the_instructions(self) -> bool:
        """Have the model read her instructions, and keep the state it is in
        then (KEEP_THE_INSTRUCTIONS). Whether it is kept: not for a file with
        no template of its own (what the prompt begins with is then not
        known here), and not when llama.cpp does not give the state."""
        if not KEEP_THE_INSTRUCTIONS or self._formatter is None:
            return False
        began = time.monotonic()
        try:
            import ctypes
            import llama_cpp
            llm = self._llm
            # The prompt as far as the end of her instructions; what follows them in the system
            # message is the time, which is new with every reply. Without its last token, which
            # may be read as one with what follows.
            made = self._formatter(messages=[{"role": "system", "content": f"{INSTRUCTIONS}\n\n."},
                                             {"role": "user", "content": "."}])
            start = made.prompt[:made.prompt.index(INSTRUCTIONS) + len(INSTRUCTIONS)]
            tokens = llm.tokenize(start.encode("utf-8"), add_bos=not made.added_special, special=True)[:-1]
            with gpu_lock:
                llm.reset()
                llm.eval(tokens)
                room = int(llama_cpp.llama_state_get_size(llm._ctx.ctx))
                state = (ctypes.c_uint8 * room)()
                size = int(llama_cpp.llama_state_get_data(llm._ctx.ctx, state, room))
            if not 0 < size <= room:
                raise RuntimeError(f"llama.cpp gave {size} bytes of state")
            self._kept = (tokens, state, size)
            print(f"[llm_engine] Her instructions are kept as read: {len(tokens)} tokens, {size / 1e6:.0f} MB, "
                  f"in {time.monotonic() - began:.2f} s")
            return True
        except Exception as e:
            self._kept = None
            print(f"[llm_engine] Her instructions are not kept as read, and are read with a prompt as before: {e}")
            return False

    def _put_the_instructions_back(self) -> None:
        """Before a reply, under the GPU's lock: the model is as it was when it had read her
        instructions, and llama-cpp-python is told so, which then reads the prompt on from
        there. If the prompt does not begin as what was kept, it reads all of it."""
        if self._kept is None:
            return
        import llama_cpp
        tokens, state, size = self._kept
        llm = self._llm
        if int(llama_cpp.llama_state_set_data(llm._ctx.ctx, state, size)) != size:
            self._kept = None
            llm.reset()
            print("[llm_engine] The kept state was not taken: her instructions are read with every prompt from now on")
            return
        llm.input_ids[:len(tokens)] = tokens
        llm.n_tokens = len(tokens)
        llm._requires_eval = True       # llama-cpp-python 0.3.38: the last token's logits are not there to answer from

    def _put_the_conversation_back(self, messages: list, keeps: bool) -> None:
        """Before a reply, under the GPU's lock: the model is as it was when it had read the
        conversation so far (the prompt up to its last message), read on from the state kept
        after the turns before or, when the prompt does not begin with them, after her
        instructions; with `keeps`, that state is kept for the next reply. Without turns, or
        when anything does not match, it is _put_the_instructions_back."""
        if self._kept is None or not KEEP_THE_CONVERSATION or len(messages) < 3:
            self._put_the_instructions_back()
            return
        began = time.monotonic()
        llm = self._llm
        try:
            import ctypes
            import llama_cpp
            made = self._formatter(messages=messages)
            bos = not made.added_special
            whole = llm.tokenize(made.prompt.encode("utf-8"), add_bos=bos, special=True)
            upto = made.prompt[:made.prompt.rindex(messages[-1]["content"])]
            tokens = llm.tokenize(upto.encode("utf-8"), add_bos=bos, special=True)[:-1]
            if whole[:len(tokens)] != tokens:
                raise ValueError("the prompt's tokens do not begin with those of the conversation")
            base = next((kept for kept in (self._turns, self._kept)
                         if kept is not None and tokens[:len(kept[0])] == kept[0]), None)
            if base is None:
                raise ValueError("the conversation does not begin with her instructions")
            known, state, size = base
            after = "after the turns before" if base is self._turns else "after her instructions"
            if int(llama_cpp.llama_state_set_data(llm._ctx.ctx, state, size)) != size:
                raise RuntimeError("llama.cpp did not take the kept state")
            llm.input_ids[:len(known)] = known
            llm.n_tokens = len(known)
            if len(tokens) > len(known):
                llm.eval(tokens[len(known):])
            if keeps and len(tokens) > len(known):
                room = int(llama_cpp.llama_state_get_size(llm._ctx.ctx))
                state = (ctypes.c_uint8 * room)()
                size = int(llama_cpp.llama_state_get_data(llm._ctx.ctx, state, room))
                self._turns = (tokens, state, size) if 0 < size <= room else None
            llm._requires_eval = True
            print(f"[llm_engine] The conversation so far is {len(tokens)} tokens, of which "
                  f"{len(tokens) - len(known)} were read now, from the state {after}, "
                  f"in {time.monotonic() - began:.2f} s")
        except Exception as e:
            self._turns = None
            print(f"[llm_engine] The conversation is read with the prompt: {type(e).__name__}: {e}")
            self._put_the_instructions_back()

    def _let_the_turns_go(self) -> None:
        """The conversation is over or forgotten: the state after it is not kept. Not under the
        GPU's lock, which a reply holds while it is written."""
        self._turns = None

    def instructions_again(self) -> None:
        """The caller's prompts in a row are over (chat_direct with `again` false)."""
        if self._loaded and self._llm is not None:
            self._instructions_again()

    def _instructions_again(self) -> None:
        """A prompt of the caller's own has been read (chat_direct), and what
        llama.cpp kept of the instructions went with it: the question after
        the greeting the boot has the model write read all of its prompt, and
        was answered a second later than any other (the 4B; 12 December).
        They are read again here, on a thread of its own, so the caller has
        its line at once; a question that comes meanwhile waits for the GPU
        no longer than it would have read them itself. Not when another such
        prompt has come since: the one after that reads them. Nothing is
        done when the state after them is kept: it is put back before each
        reply."""
        if self._kept is not None:
            return
        with self._direct_lock:
            mine = self._direct

        def read() -> None:
            began = time.monotonic()
            try:
                with self._direct_lock:
                    if mine != self._direct:
                        return
                self._read_the_instructions()
                print(f"[llm_engine] The instructions read again in {time.monotonic() - began:.2f} s, "
                      "after a prompt that was not a question's")
            except Exception as e:
                print(f"[llm_engine] The instructions were not read again: {e}")

        threading.Thread(target=read, daemon=True, name="llm-instructions").start()


# Module-level singleton
llm_engine = LLMEngine()
