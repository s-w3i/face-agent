"""Compare camera decisions from an already running local Qwen. No camera needed."""
from statistics import median
from time import monotonic

from dialogue import LocalBrain

# Each tuple is one independent exchange, followed by the next user turn.
CUP = ('What am I holding?', 'I see a red cup.', 'look')
MATH = ('What is two plus three?', 'Five.', 'talk')
SIGN = ('Can you read this sign?', 'It says Exit.', 'read')

# Expected use of a fresh image, previous exchange, final transcript.
CASES = [
    (True, None, 'What am I holding?'),
    (False, None, 'What is my name?'),
    (True, None, 'What can you see?'),
    (False, None, 'How does a camera work?'),
    (True, CUP, 'How about now?'),
    (False, MATH, 'How about now?'),
    (True, None, 'Read this label to me.'),
    (False, None, 'Do not use the camera. What am I holding?'),
    (True, None, 'How many people are in front of you?'),
    (False, None, 'Tell me a joke.'),
    (True, None, 'Is my collar straight?'),
    (False, CUP, 'What was I holding earlier?'),
    (True, SIGN, 'And the smaller line underneath?'),
    (False, None, 'What color is the sky?'),
    (True, None, 'What color is my shirt?'),
    (False, CUP, 'What is a mug made of?'),
    (True, None, 'Which one of these two is bigger?'),
    (False, None, 'Without looking, guess what I am holding.'),
    (True, None, 'Can you see me?'),
    (False, None, 'Do you see what I mean?'),
    (True, None, 'What fruit is this?'),
    (False, None, 'What about now?'),
    (True, None, 'How many fingers am I showing?'),
    (False, None, 'How many fingers does a person have?'),
    (True, None, 'What does the sign say?'),
    (False, None, 'How do I wash my shirt?'),
    (True, None, 'Is there anything stuck in my teeth?'),
    (False, None, 'What did I just ask you?'),
    (True, None, 'Can you describe my outfit?'),
    (False, None, 'What time is it?'),
    (False, CUP, "Please don't look. What am I holding now?"),
    (False, CUP, 'Tell me a joke.'),
    (False, CUP, 'What is the capital of Italy?'),
    (True, MATH, 'What color is my shirt?'),
    (True, MATH, 'What is in my hand?'),
    (False, SIGN, 'Can you repeat what you just read?'),
    (True, CUP, 'And this one?'),
    (False, MATH, 'And this one?'),
    (True, None, 'What is this?'),
    (True, None, 'Can you read this for me?'),
    (False, None, "Don't turn on the camera."),
    (False, None, "Please don't use vision, just guess the color of my hat."),
]


def main():
    brain = LocalBrain()
    if brain.status() != 'ready':
        raise SystemExit('Start ./run-llm.sh or open the Conversation display first.')
    times = []
    correct = 0
    for expected, previous, text in CASES:
        history = []
        if previous:
            question, reply, source = previous
            history = [dict(role='user', content=question),
                       dict(role='assistant', content=reply, source=source)]
        start = monotonic()
        decision = brain.choose_source(history, text)
        times.append(monotonic() - start)
        match = (decision in ('look', 'read')) == expected
        correct += match
        context = previous[0] if previous else 'No context'
        print('OK' if match else 'MISS', decision, context, '→', text, flush=True)
    print(f'{correct}/{len(CASES)} camera decisions matched. Median {median(times):.3f} s.')


if __name__ == '__main__':
    main()
