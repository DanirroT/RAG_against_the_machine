from __future__ import annotations
from pathlib import Path
# import json
from typing import Any, TYPE_CHECKING, cast
from src import (InputHolder, ChunkScorePair, Chunk,
                 get_from_json_file,
                 UnansweredQuestion, MinimalSource,
                 MinimalAnswer, StudentSearchResults,
                 StudentSearchResultsAndAnswer, StrSearcher)
from tqdm import tqdm
import json

if TYPE_CHECKING:
    from .llm_sdk import Small_LLM_Model


class StrAnswer():

    database: list[ChunkScorePair]
    k_database: list[Chunk]
    arg_inputs: InputHolder

    searcher: StrSearcher
    _llm: Small_LLM_Model | None
    llm_files: dict[str, Path]

    vocab_text_int: dict[str, int]
    vocab_int_text: dict[int, str]

    def __init__(self, ingest_database_path: Path, output_file_path: Path,
                 arg_inputs: InputHolder, question: str | None = None,
                 database: list[ChunkScorePair] | None = None,
                 to_print: bool = True) -> None:

        self.arg_inputs = arg_inputs

        self.output_file_path = output_file_path

        self._llm = None

        # if question is None:
        #     if self.arg_inputs.question is None:  # pyright: ignore
        #         raise ValueError("no question has been "
        #                          "passed by arg_inputs.")
        #     question = self.arg_inputs.question

        if database:
            self.database = database
        else:
            self.database = self._load_ingest_files(ingest_database_path)

        database_len = len(self.database)
        if not database_len:
            print("No database found. Please run the 'index' mode first.")
            return

        if question:
            self.k_database = self.search_cache(question, to_print)

            # print(f"\nTop {self.arg_inputs.k} results for query: "
            #       f"'{question}'\n")
            # print("\n".join(f"Chunk ID: {chunk.id}, Score: {chunk.score}"
            #                 for chunk in self.k_database))
            # print()

            self.gen_answer(UnansweredQuestion(question=question))

            if to_print:
                self.print()

    def _load_ingest_files(self, ingest_database_path: Path
                           ) -> list[ChunkScorePair]:

        database_ingest_out: list[ChunkScorePair] = []

        files: list[Path] | tqdm[Path] = list(ingest_database_path.rglob("*"))

        print("\nLoading Ingested Database from:", ingest_database_path)
        if len(files) > 5000:
            files = tqdm(files)

        for path in files:
            # print()
            # print(path)
            if path.is_dir():
                # print("skip", flush=True)
                continue
            elif path.is_file():
                new_file: list[dict[str, Any]] = (
                    get_from_json_file(path))
                add_chunks: list[ChunkScorePair] = []
                for chunk in new_file:
                    # print()
                    # print(chunk)
                    # print()
                    id: str = chunk["id"]
                    chunk_path: str = chunk["path"]
                    type: str = chunk["type"]
                    parent: str = chunk["parent"]
                    start_char: int = chunk["start_char"]
                    end_char: int = chunk["end_char"]
                    content: str = chunk["content"]
                    vector: list[int] = chunk["vector"]
                    add_chunks.append(ChunkScorePair(id=id, chunk=Chunk(
                        id=id, path=chunk_path, type=type, parent=parent,
                        start_char=start_char, end_char=end_char,
                        content=content, content_vector=vector), score=0))
                    # print()
                    # print(add_chunks[-1])
                    # print()
            else:
                continue

            database_ingest_out += add_chunks

        print()

        return database_ingest_out

    def search_cache(self, question: str, to_print: bool = False
                     ) -> list[Chunk]:

        class CacheException(Exception):
            pass

        k_database: list[Chunk | None] = []

        try:
            try:
                cache = StudentSearchResults(**get_from_json_file(
                    self.arg_inputs.student_search_results_path))
            except FileNotFoundError:
                raise CacheException()

            if not (cache.k == self.arg_inputs.k and
                    cache.search_results[0].question == question):
                raise CacheException()

            minimal_sources = cache.search_results[0].retrieved_sources

            chunk_lookup = {
                (chunk.chunk.path,
                 chunk.chunk.start_char,
                 chunk.chunk.end_char): chunk.chunk
                for chunk in self.database
            }

            k_database = [
                chunk_lookup.get((
                    source.path,
                    source.start_char,
                    source.end_char
                )) for source in minimal_sources]

            if None in k_database:
                raise CacheException()

        except CacheException:

            if not k_database:
                if not self.searcher:
                    self.searcher = StrSearcher(
                        Path("*"), self.output_file_path,
                        self.arg_inputs.k, None, self.database, False
                    )
                k_database = [
                    c.chunk for c in self.searcher.gen_k_database(
                        len(self.database), question, to_print)]

        return [chunk for chunk in k_database if chunk is not None]

    # def gen_k_database(self, ingest_database_path: Path,
    #                    question: str | None = None) -> None:

    def gen_answer(self, question: UnansweredQuestion | None = None
                   ) -> MinimalAnswer:

        if not self._llm:
            self._load_llm()
            self._llm = cast(Small_LLM_Model, self._llm)

        if question is None:
            raise ValueError("no question has been passed by arg_inputs.")

        # input("\aLLM Loaded. Press Enter to Continue...")

        chunk_context = self._llm.encode(
            "You are a question-answering assistant. "
            "Answer the user's question using only the provided context."
            "\nRelevant context to answer:\n")

        context_separator = self._llm.encode("\n\n")

        context_prompt_separator = self._llm.encode(
            "Extra instruction:\n"
            "- Write the answer as plain, natural-language prose.\n"
            "- Do not use square brackets, lists, or placeholders."
            "- When asked for multiple items, name the actual items separated"
            " by commas, using 'and' before the final item."
            "- Never describe what the answer should contain,"
            " provide the actual answer."
            "- The answer should be short and concise. "
            "Do not repeat or rephrase the question.\n"
            "- Terminate your answer with a '.\\n'.\n\n"
            "According to the context above, Answer the following question:\n")

        post_question_prompt = self._llm.encode(
            "\n\nFinal Answer: "
        )

        self.instructions = chunk_context

        for chunk in self.k_database:
            self.instructions += chunk.content_vector
            self.instructions += context_separator

        self.instructions += context_prompt_separator

        self.instructions += (self._llm.encode(
            question.question) + post_question_prompt)

        instructions_len = len(self.instructions)

        print(f"\aInstructions:\n\n{self._llm.decode(self.instructions)}")
        print(f"\n\nInstructions Length: {instructions_len}\n")

        added_tokens = self.instructions

        answer_str = ""

        while True:

            logit_results = self._llm.get_logits_from_input_ids(added_tokens)

            # logit_results[25] -= 2  # ':'
            logit_results[2509] -= 3  # " ['"
            logit_results[508] -= 3  # ' ['
            logit_results[364] -= 3  # " '"

            added_tokens.append(logit_results.index(max(logit_results)))

            answer_str += self._llm.decode([added_tokens[-1]])

            print(f"\nCurrent Answer:\n{repr(answer_str)}\n")

            for i in range(5):
                max_ = max(logit_results)
                index_ = logit_results.index(max_)
                print(f"Logit n{i+1}: {index_:6} -> "
                      f"{repr(self._llm.decode([index_]))},\tval: {max_}")
                logit_results[index_] = float("-inf")
            print()

            if len(added_tokens) - instructions_len > 100:
                # Stop if the answer is too long
                self.final_answer = (answer_str +
                                     "... [Answer truncated due to length]")
                break

            finisher = ".\n"

            if finisher in answer_str:
                end_str = answer_str.find(finisher) + len(finisher)
                self.final_answer = answer_str[:end_str].strip()
                break

        # print(f"\nFinal Answer:\n{repr(self.final_answer)}\n")

        return MinimalAnswer(
            question_id=question.question_id,
            question=question.question,
            answer=self.final_answer,
            retrieved_sources=list(map(
                lambda x: MinimalSource(path=x.path, start_char=x.start_char,
                                        end_char=x.end_char), self.k_database
            ))
        )

    def print(self, question: str | None = None) -> None:

        if question is None:
            raise ValueError("no question has been "
                             "passed by arg_inputs.")

        # json.dump([chunk.__dict__
        #            for chunk in self.k_database],
        #           search_file, indent=4)
        # for chunk in self.k_database:
        #     to_print = (f"{chunk.path} "
        #                 f"[{chunk.start_char}:"
        #                 f"{chunk.end_char}]")
        #     search_file.write(to_print + f"\tID: {chunk.id} - "
        #                       f"Score: {chunk.score}\n")
        #     print(to_print)
        retrieved_sources = MinimalAnswer(question=question,
                                          answer=self.final_answer)
        for chunk in self.k_database:
            retrieved_sources.retrieved_sources.append(chunk)

        print(f"The Answer to '{retrieved_sources.question}' is:")
        print(retrieved_sources.answer)
        print()

        try:

            with ((self.output_file_path).open("w") as search_file):
                json.dump(StudentSearchResultsAndAnswer(
                    search_results=[retrieved_sources],
                    k=self.arg_inputs.k).to_dict(),
                    search_file, indent=4)

        except FileNotFoundError:
            print(f"Output file '{self.output_file_path}' not found. "
                  "Please create the file and try again.")

    def _load_llm(self) -> None:

        from .llm_sdk import Small_LLM_Model
        self._llm = Small_LLM_Model(device="cpu")

        self.llm_files = self._llm.get_path_to_model_files()

        with self.llm_files["vocab"].open() as vocab_file:
            self.vocab_text_int: dict[str, int] = json.load(vocab_file)

        self.vocab_int_text = {}

        for k, v in self.vocab_text_int.items():
            self.vocab_int_text[v] = k


class FileAnswer():

    arg_inputs: InputHolder

    all_questions: list[UnansweredQuestion]
    database: list[ChunkScorePair]
    k_database_list: list[MinimalAnswer]
    output_file_path: Path

    answerer: StrAnswer
    answers_obj: StudentSearchResultsAndAnswer

    vocab_text_int: dict[str, int]
    vocab_int_text: dict[int, str]
    questions_list: list[UnansweredQuestion]

    def __init__(self, ingest_database_path: Path, output_file_path: Path,
                 arg_inputs: InputHolder,
                 database: list[ChunkScorePair] | None = None,
                 to_print: bool = True) -> None:

        self.arg_inputs = arg_inputs
        self.to_print = to_print

        self.output_file_path = output_file_path

        self.get_all_questions()
        if not self.all_questions:
            print("No questions found. Please provide a valid questions file.")
            return

        self.database = self._load_ingest_files(ingest_database_path)

        database_len = len(self.database)
        if not database_len:
            print("No database found. Please run the 'index' mode first.")
            return

        self.answerer = StrAnswer(ingest_database_path, output_file_path,
                                  arg_inputs, database=self.database,
                                  to_print=to_print)

        self.answers_obj = StudentSearchResultsAndAnswer(k=self.arg_inputs.k)

        for question in self.all_questions:
            # print(question.question)
            self.answerer.search_cache(question.question)
            print("k database got")

            # print(f"\nTop {self.arg_inputs.k} results for query: "
            #       f"'{question}'\n")
            # print("\n".join(f"Chunk ID: {chunk.id}, Score: {chunk.score}"
            #                 for chunk in self.k_database))
            # print()

            self.answers_obj.search_results.append(
                self.answerer.gen_answer(question))

            if self.to_print:
                self.print()

    def get_all_questions(self, questions_file: Path = Path(
            "data/datasets/UnansweredQuestions/dataset_docs_public.json")
            ) -> None:
        self.all_questions = []

        all_questions_json: list[dict[str, str]] = (
            get_from_json_file(questions_file)["rag_questions"]
        )

        for q in all_questions_json:
            self.all_questions.append(UnansweredQuestion(
                question=q["question"],
                question_id=q["question_id"]
            ))

    # def search_cache(self, question: str) -> list[Chunk]:
    #     try:
    #         cache = StudentSearchResults(**get_from_json_file(
    #             self.arg_inputs.student_search_results_path))
    #     except FileNotFoundError:
    #         return []

    #     if not cache.k == self.arg_inputs.k:
    #         return []

    #     minimal_sources: list[MinimalSource] = []

    #     for search_result in cache.search_results:
    #         if search_result.question == question:
    #             minimal_sources = search_result.retrieved_sources
    #             break

    #     if not minimal_sources:
    #         return []

    #     if None in k_database:
    #         return []

    #     return [chunk for chunk in k_database if chunk is not None]

    def _load_ingest_files(self, ingest_database_path: Path
                           ) -> list[ChunkScorePair]:

        database_ingest_out: list[ChunkScorePair] = []

        files: list[Path] | tqdm[Path] = list(ingest_database_path.rglob("*"))

        print("\nLoading Ingested Database from:", ingest_database_path)
        if len(files) > 500:
            files = tqdm(files)

        for path in files:
            # print()
            # print(path)
            if path.is_dir():
                # print("skip", flush=True)
                continue
            elif path.is_file():
                new_file: list[dict[str, Any]] = (
                    get_from_json_file(path))
                add_chunks: list[ChunkScorePair] = []
                for chunk in new_file:
                    # print()
                    # print(chunk)
                    # print()
                    id: str = chunk["id"]
                    chunk_path: str = chunk["path"]
                    type: str = chunk["type"]
                    parent: str = chunk["parent"]
                    start_char: int = chunk["start_char"]
                    end_char: int = chunk["end_char"]
                    content: str = chunk["content"]
                    vector: list[int] = chunk["vector"]
                    add_chunks.append(ChunkScorePair(id=id, chunk=Chunk(
                        id=id, path=chunk_path, type=type, parent=parent,
                        start_char=start_char, end_char=end_char,
                        content=content, content_vector=vector), score=0))
                    # print()
                    # print(add_chunks[-1])
                    # print()
            else:
                continue

            database_ingest_out += add_chunks

        print()

        return database_ingest_out

    """
    def gen_answer(self, question: UnansweredQuestion) -> MinimalAnswer:

        chunk_context = self._llm.encode(
            "You are a question-answering assistant. "
            "Answer the user's question using only the provided context."
            "\nRelevant context to answer:\n")

        context_separator = self._llm.encode("\n\n")

        context_prompt_separator = self._llm.encode(
            "Extra instruction:\n"
            "- Write the answer as plain, natural-language prose.\n"
            "- Do not use square brackets, lists, or placeholders."
            "- When asked for multiple items, name the actual items separated"
            " by commas, using 'and' before the final item."
            "- Never describe what the answer should contain,"
            " provide the actual answer."
            "- The answer should be short and concise. "
            "Do not repeat or rephrase the question.\n"
            "- Terminate your answer with a '.\\n'.\n\n"
            "According to the context above, Answer the following question:\n")

        post_question_prompt = self._llm.encode(
            "\n\nFinal Answer: "
        )

        self.instructions = chunk_context

        for chunk in self.k_database:
            self.instructions += chunk.content_vector
            self.instructions += context_separator

        self.instructions += context_prompt_separator

        self.instructions += (self._llm.encode(
            question.question) + post_question_prompt)

        instructions_len = len(self.instructions)

        # print(f"\aInstructions:\n\n{self._llm.decode(self.instructions)}")
        # print(f"\n\nInstructions Length: {instructions_len}\n")

        added_tokens = self.instructions

        answer_str = ""

        print(f"\nGenerating Answer for Question ID: {question.question_id}\n")

        while True:

            logit_results = self._llm.get_logits_from_input_ids(added_tokens)

            # logit_results[25] -= 2  # ':'
            logit_results[2509] -= 3  # " ['"
            logit_results[508] -= 3  # ' ['
            logit_results[364] -= 3  # " '"

            added_tokens.append(logit_results.index(max(logit_results)))

            answer_str += self._llm.decode([added_tokens[-1]])

            print(f"\nCurrent Answer:\n{repr(answer_str)}\n")

            for i in range(5):
                max_ = max(logit_results)
                index_ = logit_results.index(max_)
                print(f"Logit n{i+1}: {index_:6} -> "
                      f"{repr(self._llm.decode([index_]))},\tval: {max_}")
                logit_results[index_] = float("-inf")
            print()

            if len(added_tokens) - instructions_len > 100:
                # Stop if the answer is too long
                self.final_answer = (answer_str +
                                     "... [Answer truncated due to length]")
                break

            finisher = ".\n"

            if finisher in answer_str:
                end_str = answer_str.find(finisher) + len(finisher)
                self.final_answer = answer_str[:end_str].strip()
                break

        # print(f"\nFinal Answer:\n{repr(self.final_answer)}\n")

        return MinimalAnswer(
            question_id=question.question_id, question=question.question,
            answer=self.final_answer, retrieved_sources=list(map(
                lambda x: MinimalSource(path=x.path, start_char=x.start_char,
                                        end_char=x.end_char), self.k_database
            )))
    """

    def print(self) -> None:

        try:

            with ((self.output_file_path).open("w") as search_file):
                json.dump(self.answers_obj.to_dict(), search_file, indent=4)

        except FileNotFoundError:
            print(f"Output file '{self.output_file_path}' not found. "
                  "Please create the file and try again.")
