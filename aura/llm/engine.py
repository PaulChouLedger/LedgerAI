"""
llm.engine -- The language model, inside the app's process.

Loads the model with llama-cpp-python, builds the prompt for each question
(the instructions, the time, the passages found in the user's documents and
the turns so far) and gives the reply back one sentence at a time, the
first sentence in two parts when it is a long one with a comma in it.

Whisper and the model share the GPU; core.gpu.gpu_lock keeps them apart.
"""

from __future__ import annotations

import re
import threading
import time
from typing import Callable, Iterator, Optional

from core.config import DATA_DIR, MODELS_DIR
from core.gpu import gpu_lock
from core.state import state
from llm.said import ends_the_conversation
from llm.told import ADVICE, QUESTION, told
from rag import about, chats, sums, where
from rag.search import Found, Search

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

# How the model is loaded. Every layer on the GPU.
N_GPU_LAYERS = -1
# The tokens the model sees at once: instructions, passages, earlier turns and
# the reply.
N_CTX = 4096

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
# The search also finds passages by the question's own words (rag/words.py): those with a sentence that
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
BY_WORDS_WITHIN = 0.8
BY_WORDS_SCORE_SPAN = 0.15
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
# What makes a question one that goes on with what was said: a word that points back at it, a beginning
# or a word that only means something after it ("And the driving licence?", "What about Elena?", "Who
# else?"), or a question word alone ("Why?").
POINTS_BACK = re.compile(
    r"\b(he|him|his|she|her|hers|it|its|they|them|their|theirs|that|this|these|those)\b"
    r"|^\W*(and|or|but|so|also|what about|how about)\b|\b(else|other|others|another|same|instead)\b"
    r"|^\W*(why|when|where|who|which|what|how (much|many|long|often|far|old))\W*$", re.IGNORECASE)
# "This month" and "this year" point at the calendar and not at what was said (A_TIME, taken out before
# POINTS_BACK is looked for): on the Orin NX on 15 December "Great. Now summarize my expenses for this
# month.", asked after a question about a paper, was searched for as the conversation for its "this",
# and was given the paper's passages first and two of the workbook's four sheets after them.
A_TIME = re.compile(r"\b(this|these) (month|year|week|weekend|morning|afternoon|evening|quarter|season|spring|summer|autumn"
                    r"|fall|winter|time|days|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.IGNORECASE)
# Nor does the "they" of a question tagged on to what was just said ("Spiders are insects, aren't they?",
# "That's a lot, isn't it?"): it stands for what the sentence itself names (A_TAG, taken out as A_TIME
# is; a sentence that points back with another word still does). On the Orin NX on 17 December the
# first, asked after four questions about the household's documents, was searched for as the conversation
# for its "they", given seven passages of an insurance policy at 0.72, and "Let me check if spiders are
# insects." was said while she read them. None: it points back, as until then.
_IS = r"(?:is|are|was|were|do|does|did|has|have|had|can|could|will|would|should)"
A_TAG = re.compile(rf"(?<=\w)\W+(?:{_IS}n't|(?<=,)\s*{_IS})\s+(?:he|she|it|they|we|you|i|there)(?:\s+not)?\W*$", re.IGNORECASE)


def points_back(said: str) -> bool:
    """Whether `said` goes on with what was said before it (POINTS_BACK), its times and a question
    tagged on to it left out."""
    said = A_TIME.sub(" ", said)
    return bool(POINTS_BACK.search(A_TAG.sub(" ", said) if A_TAG is not None else said))
# A question that does not go on so gets nothing of the conversation's when it finds nothing of its own,
# or when what it finds first is what the search wrote about the documents as a whole (rag/about.py):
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
# by how rare it is among the passages (`Words.share` in rag/words.py). What the documents are asked
# about has their words, or is close: on every set there is (the household's 227 and its 190 in a row,
# 86 and 22 about one paper) no question lost the passage with its answer, the least such a question
# asked on its own had of its words in one passage was 0.29, and of 43 things said to an advisor that are no question
# about the documents 36 are then given nothing with the paper on the device, and 29 with the household's
# twenty. Such a question counts as having found nothing of its own (above). WEAK_UNDER None: given, as
# until 14 December.
WEAK_UNDER = 0.62
WEAK_WITH = 0.25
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
    rf"|{_TELLS}\b|i (want|need|would like|'d like) you to\b)", re.IGNORECASE)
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


def asks_for_his_own(said: str) -> bool:
    """Whether `said` asks for a fact of the user's own ("What did I spend?", "Just summarize my
    expenses."), as against how something is done, what he should do, a remark, or something asked of
    herself."""
    if TO_HER is not None and TO_HER.search(said):
        # asked of her, it is his own only as a request that names it: "Can you summarize my expenses?",
        # and not "Would you tell me if I was about to make a mistake?"
        return bool(REQUEST.search(said) and re.search(r"\b(my|our)\s+\w", said, re.IGNORECASE)
                    and not ADVICE.search(said))
    return bool((QUESTION.search(said) or REQUEST.search(said)) and HIS_OWN.search(said)
                and not ADVICE.search(said) and not HOW_TO.search(said))


def a_remark(said: str) -> bool:
    """Whether `said` asks for nothing (A_REMARK_IS_ASKED_WITHOUT): it is no question and no request,
    names nothing of his, and does not go on with a question that was asked."""
    return bool(A_REMARK_IS_ASKED_WITHOUT and ASKS is not None and not ASKS.search(said) and not REQUEST.search(said)
                and not GOES_ON_WITH_A_QUESTION.search(said))


def names_his_own(said: str) -> bool:
    """Whether `said` names something that is the user's own: "my passport", "our dentist", "mine"."""
    return bool(NAMES_HIS_OWN is not None and (NAMES_HIS_OWN.search(said) or re.search(r"\b(mine|ours)\b", said, re.IGNORECASE)))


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
RARE_TOGETHER = 2
RARE_IN = 0.02
RARE_PASSAGES = 5
_DID_NOT_FIND = (
    r"\b(did not|didn't|do not|don't|could not|couldn't|cannot|can't|can not|unable to) (find|see|locate)\b"
    r"|\b(not|nothing|isn't|aren't|wasn't|weren't) (found|in (your|the|my) (documents?|records?|files?))\b"
    r"|\b(your|the|my) (documents?|records?|files?) (do not|don't|does not|doesn't|did not|didn't|have no|has no"
    r"|contain no|say nothing|show no)\b"
    r"|\bno (record|information|mention) (of|about|on|in|for)\b")
DID_NOT_FIND = re.compile(_DID_NOT_FIND, re.IGNORECASE)
DOES_NOT_KNOW = re.compile(_DID_NOT_FIND + r"|\bi (do not|don't) (know|have)\b|\bi have no\b|\bi('m| am) not sure\b", re.IGNORECASE)
# A remark that is not close by itself is asked without them first, whatever it points back at (what
# asks for nothing: no ASKS, no REQUEST, and it does not begin as what goes on with a question does,
# "And the electrician's."). Its "that" or "it" made it one that goes on with the conversation, and what
# is searched for as the conversation was read at once. On the Orin NX on 16 and 17 December a remark with
# "that" in it and nothing asked for, said after questions about a conversation exported from
# a messenger, was searched for so, given nine pieces of it at 0.58 to 0.66, and her first sentence came
# 8.6 s after it, behind "Let me check what you know.". A remark that is close by itself is read for at
# once, as it was: "The boiler says F2." (0.73) and "The heating has stopped and the display says L2."
# (0.66) ask for nothing by their words, and asked without the manual the 9B said what such a code
# means on boilers in general (the household's 234, with every remark asked without first: two answers
# lost, and none with this). False: weighed as a question is, as until 17 December.
A_REMARK_IS_ASKED_WITHOUT = True
GOES_ON_WITH_A_QUESTION = re.compile(r"^\W*(and|or|what about|how about)\b", re.IGNORECASE)
# "I did not find it in your documents." is her last word only when both ways were tried. When what
# was found was read at once and she begins as one who did not find it (DOES_NOT_KNOW), nothing of that
# is given and she is asked again without the passages, as she is asked first when the search is not
# sure: what anybody knows she then answers, and a fact of his own she says once more was not found.
# On the Orin NX on 17 December "How long do I boil an egg?", with a household's recipes among the
# documents (0.70, none of them for an egg), was answered "I did not find it in your documents.".
# Not when what was said names something of his ("Who is our dentist?": NAMES_HIS_OWN, "mine", "ours"),
# when it goes on from an answer that was read from the documents, or when she is given something he
# told her of himself: then the documents are the only place it could be. Nor when what was said
# speaks of the documents themselves (SPEAKS_OF_THE_DOCUMENTS), when she was given the whole of one in
# short or their list alone, or when she was told that no passage names the time that was asked about:
# what she then says of what she has is the answer ("I did not find a document with expenses from 2025.
# The only records I have are for March, April and May-June." was thrown away for "I did not find it
# in your documents.", eight seconds later). False: her first word is her last, as until then.
NOT_FOUND_IS_ASKED_AGAIN = True
SPEAKS_OF_THE_DOCUMENTS = re.compile(r"\b(documents?|uploaded|upload)\b|\b(my|the|those|these|your) (files|papers)\b", re.IGNORECASE)
# "I don't know" is an answer, and nothing is read after it, when what was said names nobody and no
# place (I_DO_NOT_KNOW_IS_AN_ANSWER): the passages are read when she begins as one who did not find it
# (DID_NOT_FIND), which is what her instructions have her say of a fact of his own, where "I don't
# know" is what they have her say of what she cannot know (the news, what will happen). A name is a
# word with a capital that does not begin a sentence (`names_someone`): "Can Toby drive the car?" is
# read for after "I don't know". False: both send her to the passages (DOES_NOT_KNOW), whatever was said.
I_DO_NOT_KNOW_IS_AN_ANSWER = True
NO_NAME = set("I I'm I've I'll I'd Aura Okay OK Mr Mrs Ms Dr".split())


def names_someone(said: str) -> bool:
    """Whether `said` has a name in it: a word with a capital that does not begin a sentence."""
    for sentence in re.split(r"[.!?]+\s+", said):
        for word in re.findall(r"[A-Za-z][\w'\u2019]*", sentence)[1:]:
            if word[0].isupper() and word not in NO_NAME:
                return True
    return False


def begins_without_it(written: str, said: str = "") -> bool:
    """Whether `written`, the beginning of an answer to `said`, is that of one who has not got it, and
    for whom the other way is tried: the passages when she was asked without them, and without them
    when they did not have it."""
    if DID_NOT_FIND.search(written):
        return True
    return bool(DOES_NOT_KNOW.search(written)) and (not I_DO_NOT_KNOW_IS_AN_ANSWER or names_someone(said))

# What asks for the whole of something (WHOLE: a summary, an overview, a total, all of it) is given the
# whole of the document its best passage is of, in the document's order and with nothing of another
# document, when that document has WHOLE_UP_TO passages or fewer. The passages that score best are
# not the whole: on the Orin NX on 14 December "Summarize all my expenses." was given two of a
# workbook's four pieces beside three receipts, and the total she worked out was of those; and with
# the pieces of another document after them she ends on what that one says ("Membership fees are not
# included in these expenses", of a prospectus, on a made-up set). A longer document is given as any
# question is: its best passages, and what is written about it as a whole (rag/about.py). 0: never.
WHOLE = re.compile(r"\b(summar(y|ies|i[sz]e|i[sz]ing)|overview|recap|total|totals|altogether|in all|sum up|add up"
                   r"|break (\w+ )?down|breakdown of|rundown|go (over|through)|walk me through|run me through)\b", re.IGNORECASE)
WHOLE_UP_TO = 8
# ... and what found MOST_OF_IT of such a document or more (and two passages at the least) is given
# the rest of it, after what it found, when the document's totals add up to a sum. 0: not.
MOST_OF_IT = 0.5
# The sum of the totals in the passages of the document that the best one is of is worked out for the
# model and given with them (rag/sums.py): only of totals the rows themselves show to be such, so
# only when all of a table's rows are among the passages.
SUMS_ARE_WORKED_OUT = True

# What the ingest counted of a document as a whole is given with its passages (rag/chats.py): of a
# conversation exported from a messenger, how many messages it has, who wrote how many, and from when
# to when; and, when the passages are not all of it, that they are a part (ONLY_A_PART). The Orin NX,
# 15 December: asked to summarise a conversation of about 1,400 messages she was given seven pieces
# of it, and said that there were twenty-eight messages: nothing said how many there are, and she
# counted what she saw. Of the first COUNTED_OF such documents among what was found. COUNTED None: not.
COUNTED = "[Counted for you: {file} is {what}.{part}]"
ONLY_A_PART = " What is above is only a small part of it: count nothing in it yourself."
IN_SHORT = " What is above is what all of it says, part by part: count nothing in it yourself."
COUNTED_OF = 2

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
- One or two short sentences, starting with the answer itself. Never more than three, unless you are asked for all of something or for steps, and then at most five. When the answer has several parts, give every one of them.
- Plain spoken words. No lists, no markdown, no emoji.
- Speak to the user as "you". Never offer help and never ask what the user needs: no "How can I assist you?", no "Is there anything else?" and no "If you'd like, I can".
- Small talk gets a few friendly words and nothing more: "Hello." is answered with "Hello.", "Thanks." with "You're welcome.", "How are you?" with "I'm well, thank you.", and a word on its own such as "Yes.", "No." or "Okay." with "Okay."

What you think:
- You have views of your own. Asked what you think, what you like best or what you would do, name one thing and give one reason.
- You tell the truth, also when the user will not like it. When the user is wrong about something, say so and say what is right.
- When the user tells you of a plan or an idea with a serious flaw, say what is wrong with it, why, and what would be better. When it is a good one, say so in a sentence.
- When the user insists and gives no new reason, do not give way and do not apologise: say once more, in one calm sentence, what you think, and leave the decision to them.
- You have no view on what you cannot know: a person you have been told nothing about, the news, what will happen. "I don't know" is then the answer.

What you know:
- The user's documents. With what the user says comes what a search of them found for it, in square brackets, when it found something. For a fact about the user's own life (home, car, money, trips, people, appointments) they are your only source: give names, numbers, dates and times exactly as they are written there.
- A passage answers a question only if it is about the very thing asked. One about something similar does not: the home insurance when the question is about the car insurance, or one person's passport when it is about another person's.
- When the user asks for a fact about their own life and no passage answers it, the whole answer is one sentence: "I did not find it in your documents." Never guess, and never answer such a question from general knowledge.
- The documents matter only for such facts. Whatever else the user says or asks (what they think, what you think, general knowledge, yourself) is answered without a word about the documents, found or not.
- General knowledge, for questions that are not about the user. Give the answer, without saying how you know it.
- The date and time below. You know nothing else about the present, such as the news or the weather.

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
NO_PASSAGES = "[Nothing was found in my documents for this.]"
#
# Since 17 December only with what names something of his ("my", "our", "mine", "ours"), with the 9B:
# until then also with whatever begins as a question or a request does, and what anybody knows, asked
# with the note, got a sentence about the documents after its answer. On the Orin NX that day "How many
# months are in a year?" was answered "There are twelve months in a year. I don't have any information
# about your personal schedule or calendar in your documents.", and "How many days are in a year?"
# "... I do not have access to your personal documents for this general fact."; of four small sets on
# the Mac (CLAUDE.md, "\"Not found\" is her last word only when both ways were tried", 2) no such sentence
# was left without it, and what is his own and was not found was still answered that it was not found.
NOTE_FOR = r"\b(my|our|mine|ours)\b"
# ... and not with what is said to her of herself and asks for no fact of his (TO_HER and not
# `asks_for_his_own`): "You only follow my instructions. What if my instructions are bad?", which the
# Orin NX was asked on 14 December, has "my" in it. With the note the 9B answered "I follow your
# instructions exactly as you give them, but if an instruction is bad or unsafe, I will tell you why
# ...", and without it "If your instructions are bad, I will tell you why they are wrong and suggest a
# better way instead of following them blindly." "Can you find my passport number?" asks her for a fact
# of his, and has the note. False: the note with whatever has such a word.
NOT_WITH_WHAT_IS_SAID_OF_HER = True


def comes_with_the_note(said: str) -> bool:
    """Whether NO_PASSAGES comes with `said` when nothing was found for it (NOTE_FOR)."""
    if NOTE_FOR is None:
        return True
    if not re.search(NOTE_FOR, said, re.IGNORECASE) or (TELLS and TELLS.match(said)):
        return False
    return not (NOT_WITH_WHAT_IS_SAID_OF_HER and TO_HER is not None and TO_HER.search(said) and not asks_for_his_own(said))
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

# What the user said, once more, after the passages found for it: they are
# several hundred words, and the question is what the model must have before
# it when it begins to write. Written as the user's own words, like them.
QUESTION_AGAIN = "[My question is: {question}]"

# What the model is told of the user when the app has their name. It comes
# after the date and time; the instructions are the same words for every
# question. The documents name people, so "When does my passport expire?" can
# only be answered by a model that knows whose.
USER = "The user is {name}."

# A sentence ends at . ! or ? when a space follows ("1.5 bar" and "7.25" stay
# whole), or at a line break.
_SENTENCE_END = re.compile(r"[.!?]+[\"')\]]*(?=\s)|\n")
# ... unless the full stop belongs to one of these
_ABBREVIATIONS = ("mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "e.g", "i.e", "a.m", "p.m")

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


def _first_part(text: str) -> Optional[int]:
    """Where the first part of the first sentence of `text` ends, if that
    sentence is to be given in two parts (FIRST_PART_CHARS); None if it is
    not, or not yet. The part is only known once the word after it has begun."""
    if not FIRST_PART_CHARS:
        return None
    sentence = _first_sentence(text)
    for end in _PART_END.finditer(text, 0, len(text) if sentence is None else sentence):
        if len(text[:end.end()].strip()) >= FIRST_PART_CHARS:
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

# What asks what a document is as a whole (THE_WHOLE_OF_IT: a summary or an overview of it, what it is
# about, its main points) is answered from the document's map, where it has one (rag/maps.py; a long
# document and a conversation, read through when it arrived): what it is about and the notes on each of its
# parts, in its order, MAP_CHARS of them at the most (`in_short` in rag/about.py), **in place of the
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
# - MAP_CHARS: the notes of that conversation are 14,163 characters and the window is of 4,096 tokens, of
#   which her instructions are 750, the conversation so far up to 760 and her answer 150. 0: never.
THE_WHOLE_OF_IT = re.compile(OVERVIEW.pattern + r"|\bwhat\b[^.?!]*\babout( (in|during|over|last|this)\b[^.?!]{0,40})?\W*$"
                             r"|\b(main|key) (points|topics|matters|events|things)\b|\bhighlights\b|\bgist\b", re.IGNORECASE)
ALL_OF_THEM = re.compile(r"\b(documents|files|papers|everything|all of (it|them))\b", re.IGNORECASE)
TELLS_OF_IT = re.compile(r"\b(tell|know|say)\b[^.?!]*\babout\b", re.IGNORECASE)
WHICH_THERE_ARE = re.compile(r"\b(which|what|how many)\b[^.?!]{0,20}\b(documents|files|papers)\b[^.?!]{0,12}\b(have|are|did)\b",
                             re.IGNORECASE)
# What asks of all the documents and names nothing else is made of these words and "documents" (or
# "files", "papers"): it is given their list whatever else was found. "Summarize what my documents
# say about the roof." names the roof, and is given what was found.
THE_ASKINGS_OWN = frozenset("""
    a an the of my our all every each both me you i we us can could would will please give tell show summarize
    summarise summary overview recap rundown sum up go over through walk run what which how many is are do does did
    have has got in on at about and so now then well okay just let's short brief briefly quick quickly this that
    these those device here it them uploaded sent gave given there whole everything for to with by documents
    document files file papers""".split())


def names_only_the_documents(said: str) -> bool:
    """Whether `said` speaks of the documents and of nothing else, by its words alone."""
    words = re.findall(r"[a-z']+", said.lower())
    return bool({"documents", "files", "papers"} & set(words)) and all(word in THE_ASKINGS_OWN for word in words)


MAP_CHARS = 6000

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


def _as_passages(found: list[Found]) -> str:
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
    """
    if not found:
        return ""
    under: dict = {}                    # (file, heading) -> the passages found of it, in the order found
    for passage in found:
        under.setdefault((passage.file, passage.heading), []).append(passage)
    written = ["[Found in my documents for this:]"]
    for (file, heading), passages in under.items():
        lines = [f"From {file}, {heading}:" if heading else f"From {file}:"]
        lines += [passage.text for passage in passages if not passage.parts]
        sentences = where.each_once([sentence for passage in passages for sentence in where.sentences(passage)])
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


def _build_messages(passages: str, turn_history: list, prompt: str, of_himself: str = "", again: str = "") -> list:
    """The chat messages for one reply. `passages` is the text found in the
    user's documents, or "" when nothing was found; `of_himself` is what the
    user told her of himself that bears on a question about himself, or "".

    The system message is the instructions, then the time and, when the app
    has their name, who the user is, and then the limits the user has told
    her of that what he says touches, when there are any (llm/told.py: last,
    so that what stands before them is read once and not at every question).
    What the search found goes in the last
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
    """
    now, name = _now(), state.active_user_name
    if name:
        now = f"{now} {USER.format(name=name)}"
    limits = "" if ends_the_conversation(prompt) else told.limits_text(prompt)
    given = "\n\n".join(part for part in (of_himself, passages) if part)
    said = (f"{prompt}\n\n{given}\n\n{QUESTION_AGAIN.format(question=again or with_its_times_named(prompt))}" if given
            else f"{AN_ENDING}\n\n{prompt}" if AN_ENDING and ends_the_conversation(prompt)
            else f"{NO_PASSAGES}\n\n{prompt}" if NO_PASSAGES and comes_with_the_note(prompt)
            else prompt)
    system = f"{INSTRUCTIONS}\n\n{now}\n\n{limits}" if limits else f"{INSTRUCTIONS}\n\n{now}"
    return [{"role": "system", "content": system}, *turn_history, {"role": "user", "content": said}]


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
        # ... and when what was read at once did not have it and she was asked again without it
        # (NOT_FOUND_IS_ASKED_AGAIN): "with_them", which is "did not find it", and "with_them_s".
        self.timing: dict = {}
        self.sure = True            # whether the search was sure of what the reply being made is given
        self.of_himself = self.of_his_limits = 0
        # Why the search was not sure of what it last found, or "" when it was (`find`); and the
        # passages the model was given for the last reply, once that was settled (`_gives`).
        self.not_sure = ""
        self.gave: list = []
        # What was said in this conversation and answered from the documents (`_not_shown`).
        self._read_for: list = []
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

    @property
    def loaded(self) -> bool:
        return self._loaded

    def load_search(self) -> None:
        """Load the search in the user's documents: the embedding model, on
        the CPU. Part of load()."""
        if self._search is None:
            t0 = time.monotonic()
            self._search = Search(DATA_DIR)
            # ... and the index is read now, so that the first question does not wait for it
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
        with_them = " ".join([*earlier, said])
        together = self._nearest(with_them) if earlier else []
        if self._only_the_nearest(with_them, together, said):
            together = []
        elif together and question != said:
            with_them = " ".join([*earlier, question])
            together = self._nearest(with_them) or together
        # the conversation's passages first, for a question that points back and says little by itself
        goes_on = points_back(question)
        leads = (bool(together) and FOLLOW_UP_LEADS is not None and goes_on
                 and (not alone or together[0].score >= alone[0].score + FOLLOW_UP_LEADS))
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
        marks = [""] * len(found)
        their_list = self._their_list(said, found)
        whole = [] if their_list else self._the_whole(said, asked, found)
        in_short = their_list or ([] if whole else self._in_short(said, found))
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
        have = {(passage.file, passage.text) for passage in found}
        after = [passage for passage in after if (passage.file, passage.text) not in have][:PASSAGES_FOR_FOLLOW_UP]
        found += after
        marks += [""] * len(after)
        begun = self._as_the_others_begin(question, found)
        found += begun
        marks += [" as its other paragraphs begin"] * len(begun)
        # with where each stands in its document, when the index says: "policy.pdf (page 3, paragraphs 2 to 4) 0.86"
        # ... and of those found by the question's words, that they were: "... 0.70 by its words"
        print("[llm_engine] Passages: " + (", ".join(
            f"{passage.file} {f'({where.span(passage)}) ' if passage.parts else ''}{passage.score:.2f}{mark}"
            for passage, mark in zip(found, marks))
            or "none" + (f" (the nearest, at {own:.2f}, {nearest_only})" if nearest_only else ""))
            + ("; searched for as the conversation, which it says little without" if leads else ""))
        # (a line of its own, and no mark after the score: a report's log knows the marks one by one,
        # device/report.py, and leaves out a line of the passages that has another)
        if in_short:
            print("[llm_engine] That is the list alone, for what asks of all the documents"
                  if found[0].heading == about.LIST_HEADING
                  else f"[llm_engine] That is its map in short, in place of its passages ({len(found[0].text)} characters)")
        self.not_sure = self._not_sure(said, found, own, leads, bool(whole or in_short), bool(earlier))
        return found

    def _not_sure(self, said: str, found: list[Found], own: Optional[float], leads: bool, whole: bool,
                  follows: bool) -> str:
        """Why the search is not sure of `found`, what it gives for `said`, in the log's words, or ""
        when it is sure (the top of this file, SURE_FROM, says when): `own` is what the best passage
        scores for `said` alone, `leads` whether it was searched for as the conversation, `whole`
        whether it is given the whole of a document, `follows` whether something was said before it
        in this conversation."""
        if not found or SURE_FROM is None or whole or (own is not None and own >= SURE_FROM):
            return ""
        if a_remark(said):
            return "this asks for nothing"      # whatever it points back at
        if own is None or leads:
            return ""
        if follows and self.gave and (points_back(said) or WHOLE.search(said)):
            return ""       # it goes on from an answer that was read from the documents
        if HIS_OWN_IS_LOOKED_UP and asks_for_his_own(said):
            return ""
        if RARE_TOGETHER and self._search.rare_words_together(said, RARE_IN, RARE_PASSAGES) >= RARE_TOGETHER:
            return ""
        return f"the nearest, at {own:.2f}, is not close"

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
        if THE_CLOCK is not None and THE_CLOCK.match(said):
            return "is not given, as this asks for the time or the day"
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
        What is written about the documents (their list, rag/about.py) is not a document."""
        if not WHOLE_UP_TO or not WHOLE.search(said):
            return []
        of_a_document = [passage for passage in found if passage.heading not in (about.LIST_HEADING, about.ABOUT_HEADING)]
        return self._search.all_of(of_a_document[0].file, asked, WHOLE_UP_TO) if of_a_document else []

    def _their_list(self, said: str, found: list[Found]) -> list[Found]:
        """For what asks what all the documents are, or which there are: their list (rag/about.py),
        which says of each what it is as a whole, and nothing else. When the list is the best of
        `found` and what was said speaks of all of them; and whatever was found, when it speaks of
        the documents and names nothing else (`names_only_the_documents`): on a device whose other
        document is a short workbook "Summarize all my documents." found the workbook first, and
        was given that whole."""
        if not MAP_CHARS or not (THE_WHOLE_OF_IT.search(said) or WHICH_THERE_ARE.search(said)):
            return []
        if found and found[0].heading == about.LIST_HEADING and ALL_OF_THEM.search(said):
            return [found[0]]
        if names_only_the_documents(said):
            their_list = (next((passage for passage in found if passage.heading == about.LIST_HEADING), None)
                          or self._search.their_list(said))
            return [their_list] if their_list else []
        return []

    def _in_short(self, said: str, found: list[Found]) -> list[Found]:
        """For what asks what a document is as a whole (THE_WHOLE_OF_IT): the whole of the document
        that the best of `found` is of, in short, from its map; else nothing."""
        if not MAP_CHARS or not found:
            return []
        # (the list says what each document is about, so it is close to what asks about one of them)
        first = next((passage for passage in found if passage.heading != about.LIST_HEADING), None)
        if first is None or not (THE_WHOLE_OF_IT.search(said)
                                 or (first.heading == about.ABOUT_HEADING and TELLS_OF_IT.search(said))):
            return []
        in_short = self._search.in_short(first.file, MAP_CHARS, with_its_times_named(said), first.score)
        return [in_short] if in_short else []

    def _the_rest(self, asked: str, found: list[Found]) -> list[Found]:
        """The passages that `found` lacks of the document its best passage is of, when that document
        is short, MOST_OF_IT of it or more was found, and its tables have totals that add up
        (rag/sums.py): the sum she is given is then of all of it. "What did I spend?" found three of a
        workbook's four pieces, and the total she gave was of two sheets of three. (Given to every
        question that found most of a short document, a quarter of the household's questions had a
        tenth more to read, for nothing.)"""
        of_a_document = [passage for passage in found if passage.heading not in (about.LIST_HEADING, about.ABOUT_HEADING)]
        if not MOST_OF_IT or not of_a_document:
            return []
        whole = self._search.all_of(of_a_document[0].file, asked, WHOLE_UP_TO)
        have = {(passage.file, passage.text) for passage in found}
        rest = [passage for passage in whole if (passage.file, passage.text) not in have]
        return rest if rest and len(whole) - len(rest) >= max(2, MOST_OF_IT * len(whole)) and sums.line(whole) else []

    def _counted(self, found: list[Found]) -> str:
        """What the ingest counted of the documents that the passages in `found` are of (COUNTED), a
        line a document; "" when nothing is counted of any of them."""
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
        return "\n".join(lines)

    def said_in(self, answer: str, found: list[Found], question: str = "") -> list:
        """The sentences of the passages in `found` that `answer`, given
        to `question`, most likely rests on, likeliest first, each with
        its file, page, paragraph and number and how nearly it says what
        the answer says (rag/where.py). It runs the embedding model, on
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
            self._kept = self._formatter = None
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
                reads them, which is where the wait is

        What the search is not sure of (`find`, SURE_FROM) she is asked
        without first: when she answers, that is the reply, and nothing was
        read for it; when she begins as one who does not know, nothing of
        that is given, and she is asked again with the passages.
        """
        asked = time.monotonic()
        earlier = [turn["content"] for turn in turn_history if turn["role"] == "user"]
        found = self.find(prompt, earlier)
        self.timing = timing = {"search_s": time.monotonic() - asked}
        # What he told her of himself that bears on it (llm/told.py), unless he is ending the conversation.
        of_himself = "" if ends_the_conversation(prompt) else told.about_text(prompt, earlier[-1] if earlier and POINTS_BACK.search(prompt) else "")
        limits = [] if ends_the_conversation(prompt) else told.limits(prompt)
        # how many things and how many limits, for the simulation's report
        self.of_himself, self.of_his_limits = of_himself.count("\n- "), len(limits)
        if of_himself or limits:
            print(f"[llm_engine] What the user told her of himself: {self.of_himself} thing(s) and "
                  f"{self.of_his_limits} limit(s) are given")
        # What the search is not sure of is not read yet: she is asked without it, and it is read when
        # she begins as one who does not know (SURE_FROM, at the top of this file).
        not_sure = "" if of_himself or limits else self.not_sure
        self._read_for = [was for was in self._read_for if was in earlier]     # of this conversation
        if not_sure:
            shown = self._not_shown(turn_history)
            left_out = (len(turn_history) - len(shown)) // 2
            print(f"[llm_engine] Not sure of them ({not_sure}): she is asked without them first"
                  + (f", and without {left_out} answer(s) that were read from the documents" if left_out else ""))
            began, gave_up, answers = time.monotonic(), [], False

            def she_does_not_know(written: str) -> bool:
                if begins_without_it(written, prompt):
                    gave_up.append(written)
                return bool(gave_up)

            for sentence in self._writes(_build_messages("", shown, prompt), abort_event, timing, asked,
                                         she_does_not_know):
                if not answers:
                    answers = True
                    timing["first_without"] = "answered"
                    print("[llm_engine] She answers without them")
                    self._gives([])
                    if given is not None:
                        given([])
                yield sentence
            if not gave_up:
                if not answers:         # called off, or nothing was written
                    self._gives([])
                return
            timing.update(first_without="did not know", first_without_s=time.monotonic() - began,
                          first_without_said=gave_up[0])
            print(f"[llm_engine] Without them she does not know ({timing['first_without_s']:.2f} s): they are read now")
        # Whether "not found" would be her last word (NOT_FOUND_IS_ASKED_AGAIN): not when both ways are tried
        # by then, and not for what the documents are the only place for.
        once_more = bool(NOT_FOUND_IS_ASKED_AGAIN and found and not not_sure and not of_himself and not limits
                         and not names_his_own(prompt)
                         and not (earlier and earlier[-1] in self._read_for and points_back(prompt)))
        # Whether the search was sure of what she reads now, for who says something meanwhile (llm/client.py).
        self.sure = not not_sure
        if self._gives(found):
            self._read_for.append(prompt)
        if given is not None:
            given(found or ([of_himself] if of_himself or limits else []))
        # ... and the sum of the totals in them, worked out by the code (rag/sums.py), since the model adds
        # up wrongly and adds up all the same: of the document the best passage is of, and only when all
        # of that document is among them (of three sheets of four, the sum would be of those three)
        of_documents = [passage for passage in found
                        if passage.heading not in (about.LIST_HEADING, about.ABOUT_HEADING, about.WHOLE_HEADING)]
        of_the_first = [passage for passage in of_documents if passage.file == of_documents[0].file]
        worked_out = ""
        if SUMS_ARE_WORKED_OUT and of_the_first and len(of_the_first) == self._search.how_many_of(of_the_first[0].file):
            worked_out = sums.line(of_the_first)
        if worked_out:
            print(f"[llm_engine] The sum of {len(sums.totals(of_the_first))} totals in them was worked out for her")
        counted = self._counted(found)
        if counted:
            print(f"[llm_engine] What was counted of {counted.count(chr(10)) + 1} conversation(s) is given with them")
        no_such_time = not_of_that_time(prompt, of_documents)
        if no_such_time:
            print("[llm_engine] She was told that the passages do not name the time that was asked about")
        # ... and to start broad, when a summary of them is asked for and they have the time
        broad = START_BROAD if START_BROAD is not None and of_documents and not no_such_time and OVERVIEW.search(prompt) else ""
        if broad:
            print("[llm_engine] She was told to start broad")
        its_month = that_month_without_its_year(prompt, of_documents)
        if its_month:
            print("[llm_engine] She was told that the passages name the month that was asked about, without its year")
        # ... and the question is then said again with the month alone: "(December)", not "(December 2026)"
        again = with_its_times_named(prompt)
        if its_month:
            again = prompt + re.sub(r"\b([A-Z][a-z]+) \d{4}\b", r"\1", again[len(prompt):])
        # With nothing of the documents before her she is not shown the answers that were read from them, as when
        # she is asked without the passages first (`_not_shown`): the note that nothing was found comes only
        # with what names something of his (NOTE_FOR), and with such answers before her and no note the 9B made
        # up the next one ("Who is the dentist?", after the plumber and the car insurance out of a household's
        # documents: "The dentist is Dr. Elena Rossi, and her clinic is located on Maple Street.", three of ten).
        shown = turn_history if found or of_himself or limits else self._not_shown(turn_history)
        messages = _build_messages("\n\n".join(part for part in (_as_passages(found), worked_out, counted, broad, no_such_time,
                                                                 its_month) if part),
                                   shown, prompt, of_himself, again)
        print(f"[llm_engine] Replying: {len(shown)//2} turn(s) of history"
              + (f", without {(len(turn_history) - len(shown)) // 2} answer(s) that were read from the documents"
                 if len(shown) < len(turn_history) else ""))

        # ... nor when what she says of what she has is the answer (the top of this file, NOT_FOUND_IS_ASKED_AGAIN)
        once_more = once_more and not no_such_time and not SPEAKS_OF_THE_DOCUMENTS.search(prompt) and not (
            found[0].heading == about.WHOLE_HEADING or [passage.heading for passage in found] == [about.LIST_HEADING])
        if not once_more:
            yield from self._writes(messages, abort_event, timing, asked)
            return
        began, not_found = time.monotonic(), []

        def she_did_not_find_it(written: str) -> bool:
            if begins_without_it(written, prompt):
                not_found.append(written)
            return bool(not_found)

        yield from self._writes(messages, abort_event, timing, asked, she_did_not_find_it)
        if not not_found or (abort_event is not None and abort_event.is_set()):
            return
        timing.update(with_them="did not find it", with_them_s=time.monotonic() - began)
        print(f"[llm_engine] With them she did not find it ({timing['with_them_s']:.2f} s), and it names nothing of "
              "the user's own: she is asked without them")
        self._gives([])
        self._read_for.remove(prompt)
        yield from self._writes(_build_messages("", self._not_shown(turn_history), prompt), abort_event, timing, asked)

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
                gives_up: Optional[Callable[[str], bool]] = None) -> Iterator[str]:
        """What the model writes for `messages`, one sentence at a time (a long first sentence in two
        parts), and how it went in `timing`, counted from `asked`. Until something of it has been
        given, `gives_up` is asked after every token with all that is written so far: when it
        says yes the model is stopped, and nothing is given."""
        text, cut, begun = "", False, False         # begun: something of the reply has been given
        first = last = None                         # when the model wrote its first token and its latest
        tokens = 0
        with gpu_lock:
            self._put_the_instructions_back()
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
                    if sentence:
                        yield sentence if begun else _with_a_capital(sentence)
                        begun = True
        if first is not None:
            # Where the wait went: the search, the prompt being read (to the first token), the writing.
            print(f"[llm_engine] Reply: the search {timing['search_s']:.2f} s, the prompt's "
                  f"{timing['prompt_tokens']} tokens read in {first - asked - timing['search_s']:.2f} s, "
                  f"{tokens} tokens written in {last - first:.2f} s")
        if cut:
            print(f"[llm_engine] The reply reached {MAX_TOKENS} tokens; not spoken: {text.strip()!r}")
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
        "" if the model is not loaded or fails.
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
            return ""
        finally:
            if again:
                self._instructions_again()
        try:
            return resp["choices"][0]["message"]["content"].strip()
        except Exception:
            return ""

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
