from __future__ import annotations
from pathlib import Path
# import json
from typing import TYPE_CHECKING, Any
from src import (InputHolder, ChunkScorePair, Chunk, MinimalSearchResults,
                 get_from_json_file, load_ingest_files,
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

    searcher: StrSearcher | None = None
    _llm: Small_LLM_Model | None
    # llm_files: dict[str, Path]

    # vocab_text_int: dict[str, int]
    # vocab_int_text: dict[int, str]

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
            self.database = load_ingest_files(ingest_database_path)

        if not len(self.database):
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
                self.print(question)

    def search_cache(self, question: str, to_print: bool = False
                     ) -> list[Chunk]:

        class CacheException(Exception):
            pass

        k_database: list[Chunk | None] = []

        try:
            try:
                raw = get_from_json_file(
                    self.arg_inputs.student_search_results_path)

                search_results_raw: dict[str, Any] = raw["search_results"][0]

                # print(f"cache_raw: {type(search_results_raw)}\n\n",
                #       search_results_raw)

                # print("Extracted:\n\n", e_question_id, e_question,
                #       e_retrieved_sources, sep="\n\n")

                # print("\n\n")
                # print("cache_treated:\n\n", search_results)

                # raise Exception("Testing cache search results")

                cache = StudentSearchResults(
                    search_results=[MinimalSearchResults(
                        question_id=search_results_raw["question_id"],
                        question=search_results_raw["question"],
                        retrieved_sources=[MinimalSource(
                            path=source["file_path"],
                            start_char=source["first_character_index"],
                            end_char=source["last_character_index"])
                            for source in (
                                search_results_raw["retrieved_sources"])])],
                    k=raw["k"])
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

            if self.searcher is None:
                self.searcher = StrSearcher(
                    Path("*"), self.output_file_path,
                    self.arg_inputs.k, None, self.database, False
                )
            k_database = [
                c.chunk for c in self.searcher.gen_k_database(
                    len(self.database), question, to_print)]

        return [chunk for chunk in k_database if chunk is not None]

    def gen_answer(self, question: UnansweredQuestion | None = None
                   ) -> MinimalAnswer:

        if not self._llm:
            self._llm = self._load_llm()

        if question is None:
            raise ValueError("no question has been passed by arg_inputs.")

        self.gen_instructions(question)
        instructions_len = len(self.instructions)
        added_tokens = self.instructions

        # print(f"\aInstructions:\n\n{self._llm.decode(self.instructions)}")
        # print(f"\n\nInstructions Length: {instructions_len}\n")

        print("\nGenerating answer for question:",
              question.question, flush=True)
        # print()

        # input("\aLLM Loaded. Press Enter to Continue...")

        answer_str = ""
        answer_len = 0

        while True:

            logit_results = self._llm.get_logits_from_input_ids(added_tokens)

            # logit_results[25] -= 2  # ':'
            logit_results[2509] -= 3  # " ['"
            logit_results[508] -= 3  # ' ['
            logit_results[364] -= 3  # " '"

            added_tokens.append(logit_results.index(max(logit_results)))

            answer_str += self._llm.decode([added_tokens[-1]])

            print(repr(answer_str), end="\r", flush=True)

            # for i in range(5):
            #     max_ = max(logit_results)
            #     index_ = logit_results.index(max_)
            #     print(f"Logit n{i+1}: {index_:6} -> "
            #           f"{repr(self._llm.decode([index_]))}\tval: {max_}")
            #     logit_results[index_] = float("-inf")
            # print()

            if len(added_tokens) - instructions_len > 100:
                # Stop if the answer is too long
                self.final_answer = (answer_str +
                                     "... [Answer truncated due to length]")
                break

            finisher1 = ".\n"
            finisher2 = ".\\n"

            if answer_len != 10:
                answer_len = len(answer_str)
            if answer_len > 10:
                answer_len = 10

            if finisher1 in answer_str[-answer_len:]:
                end_str = answer_str.find(finisher1) + 1
                self.final_answer = answer_str[:end_str].strip()
                break

            if finisher2 in answer_str[-answer_len:]:
                end_str = answer_str.find(finisher2) + 1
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

    def gen_instructions(self, question: UnansweredQuestion) -> None:

        if not self._llm:
            return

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
        min_answer = MinimalAnswer(question=question, answer=self.final_answer)
        for chunk in self.k_database:
            min_answer.retrieved_sources.append(
                MinimalSource(path=chunk.path,
                              start_char=chunk.start_char,
                              end_char=chunk.end_char))

        print(f"\nThe Answer to '{min_answer.question}' is:")
        print(min_answer.answer)
        print()

        try:

            with ((self.output_file_path).open("w") as search_file):
                json.dump(StudentSearchResultsAndAnswer(
                    search_results=[min_answer],
                    k=self.arg_inputs.k).to_dict(),
                    search_file, indent=4)

        except FileNotFoundError:
            print(f"Output file '{self.output_file_path}' not found. "
                  "Please create the file and try again.")

    def _load_llm(self) -> Small_LLM_Model:

        print("\nActivating LLM. This may take a Moment.")

        from .llm_sdk import Small_LLM_Model
        return Small_LLM_Model(device="cpu")

        # self.llm_files = self._llm.get_path_to_model_files()

        # with self.llm_files["vocab"].open() as vocab_file:
        #     self.vocab_text_int: dict[str, int] = json.load(vocab_file)

        # self.vocab_int_text = {}

        # for k, v in self.vocab_text_int.items():
        #     self.vocab_int_text[v] = k


class FileAnswer():

    arg_inputs: InputHolder

    all_questions: list[UnansweredQuestion]
    database: list[ChunkScorePair]
    output_file_path: Path

    answerer: StrAnswer
    searcher: StrSearcher | None = None
    answers_obj: StudentSearchResultsAndAnswer

    def __init__(self, ingest_database_path: Path, output_file_path: Path,
                 arg_inputs: InputHolder,
                 to_print: bool = True) -> None:

        self.arg_inputs = arg_inputs
        self.to_print = to_print

        self.output_file_path = output_file_path

        self.get_all_questions()
        if not self.all_questions:
            print("No questions found. Please provide a valid questions file.")
            return

        self.database = load_ingest_files(ingest_database_path)

        if not len(self.database):
            print("No database found. Please run the 'index' mode first.")
            return

        self.answerer = StrAnswer(ingest_database_path, output_file_path,
                                  arg_inputs, database=self.database,
                                  to_print=False)

        self.answers_obj = StudentSearchResultsAndAnswer(k=self.arg_inputs.k)

        for question in tqdm(self.all_questions):
            # print(question.question)
            self.answerer.k_database = self.search_cache(question.question)
            print("k database got")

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

            if not (cache.k == self.arg_inputs.k):
                raise CacheException()

            minimal_sources: list[MinimalSource] | None = None

            for search_result in cache.search_results:
                if search_result.question == question:
                    minimal_sources = search_result.retrieved_sources
                    break

            if minimal_sources is None:
                raise CacheException()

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

            if self.searcher is None:
                self.searcher = StrSearcher(
                    Path("*"), self.output_file_path,
                    self.arg_inputs.k, None, self.database, False
                )
            k_database = [
                c.chunk for c in self.searcher.gen_k_database(
                    len(self.database), question, to_print)]

        return [chunk for chunk in k_database if chunk is not None]

    def print(self) -> None:

        try:

            with ((self.output_file_path).open("w") as search_file):
                json.dump(self.answers_obj.to_dict(), search_file, indent=4)

        except FileNotFoundError:
            print(f"Output file '{self.output_file_path}' not found. "
                  "Please create the file and try again.")
