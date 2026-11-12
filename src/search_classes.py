from __future__ import annotations
from pathlib import Path
# import json
from typing import Any, cast
from src import (InputHolder, ChunkScorePair, Chunk,
                 get_from_json_file,
                 UnansweredQuestion, MinimalSearchResults,
                 StudentSearchResults)
from math import log, e, sqrt
from tqdm import tqdm
import json


class StrSearcher():

    database: list[ChunkScorePair]
    k_database: list[ChunkScorePair]
    output_file_path: Path

    # arg_inputs: InputHolder
    k: int
    question: str | None

    vocab_text_int: dict[str, int]
    vocab_int_text: dict[int, str]

    to_print: bool

    def __init__(self, ingest_database_path: Path, output_file_path: Path,
                 k: int, question: str | None = None,
                 database: list[ChunkScorePair] | None = None,
                 to_print: bool = True) -> None:

        # self.arg_inputs = arg_inputs
        self.k = k

        self.output_file_path = output_file_path

        if database:
            self.database = database
        else:
            self.database = self._load_ingest_files(ingest_database_path)

        database_len = len(self.database)
        self.k_database = []
        if not database_len:
            print("No database found. Please run the 'index' mode first.")
            return

        self.gen_k_database(database_len, question, to_print)

        # print(f"\nTop {self.k} results for query: "
        #       f"'{question}'\n")
        # print("\n".join(f"Chunk ID: {chunk.chunk.id}, Score: {chunk.score}"
        #                 for chunk in self.k_database))

        if to_print:
            self.print()

    def _load_ingest_files(self, ingest_database_path: Path
                           ) -> list[ChunkScorePair]:

        database_ingest_out: list[ChunkScorePair] = []

        files: list[Path] | tqdm[Path] = list(ingest_database_path.rglob("*"))

        print("\nLoading Ingested Database from:", ingest_database_path)
        if len(files) > 50:
            files = tqdm(files)

        for path in files:
            # print()
            # print(path)
            if path.is_dir():
                # print("skip", flush=True)
                continue
            elif path.is_file():
                if path.suffix.lower() != ".json":
                    # print("skip", flush=True)
                    continue
                new_file: list[dict[str, Any]] = (
                    get_from_json_file(path))
                add_chunks: list[ChunkScorePair] = []
                for chunk in new_file:
                    # print()
                    # print(chunk)
                    # print()
                    chunk_id: str = chunk["id"]
                    chunk_path: str = chunk["path"]
                    chunk_type: str = chunk["type"]
                    parent: str = chunk["parent"]
                    start_char: int = chunk["start_char"]
                    end_char: int = chunk["end_char"]
                    content: str = chunk["content"]
                    vector: list[int] = chunk["vector"]
                    add_chunks.append(ChunkScorePair(id=chunk_id, chunk=Chunk(
                        id=chunk_id, path=chunk_path, type=chunk_type,
                        parent=parent, start_char=start_char,
                        end_char=end_char, content=content,
                        content_vector=vector)))
                    # print()
                    # print(add_chunks[-1])
                    # print()
            else:
                continue

            database_ingest_out += add_chunks

        print()

        return database_ingest_out

    def gen_k_database(self, database_len: int,
                       question: str | None = None,
                       to_print: bool = True) -> list[ChunkScorePair]:

        for chunk in self.database:
            chunk.score = 0

        if not question:
            raise ValueError("no question has been passed to gen_k_database.")

        if question is None:  # pyright: ignore
            raise ValueError("no question has been "
                             "passed by arg_inputs.")

        # print()
        # print(question)
        # print()

        avg_chunk_len = (sum(len(chunk.chunk.content_vector)
                             for chunk in self.database) / database_len)
        bm25_k1 = 1.4
        bm25_b = 0.75
        title_weight = 3.0

        # for chunk in self.database:
        #     print(chunk.chunk.id.replace(".", " ").lower(),
        #           chunk.chunk.content.lower(), sep="\n---\n")

        # input()

        values: list[set[str]] | tqdm[set[str]] = list(
            self.complex_split(question).values())

        complex_id_split: dict[ChunkScorePair, dict[str, set[str]]] = {}

        for chunk in self.database:
            complex_id_split[chunk] = self.complex_split(
                chunk.chunk.id)

        if to_print:
            print("\nGathering Chunks for:", question, "\n")
            if len(values) > 1000:
                values = tqdm(values)

        for variants in values:

            chunks_containing_q = sum(
                1 for chunk in self.database
                if any(
                    variant in chunk.chunk.content.lower()
                    for variant in variants
                )
            )

            idf_result = log(
                1 + ((database_len - chunks_containing_q + 0.5) /
                     (chunks_containing_q + 0.5)), e)

            for chunk in self.database:

                word_frequency = max(
                    chunk.chunk.content.lower().count(variant)
                    for variant in variants
                )

                bm25_component = (
                    (idf_result * ((bm25_k1 + 1) * word_frequency)) /
                    (bm25_k1 * (1 - bm25_b + (bm25_b * (
                        len(chunk.chunk.content_vector) / avg_chunk_len)))
                        + word_frequency))

                title_score_list = [0]

                for id_variants in (complex_id_split[chunk].values()):
                    title_score_list.append(
                        sum(1 for q_var in variants
                            if q_var in id_variants)
                    )

                title_score = max(title_score_list) * title_weight

                chunk.score += title_score + bm25_component

        # for chunk in self.database:
        #     print(f"Chunk ID: {chunk.chunk.id}, Score: {chunk.score}")

        self.database.sort(key=lambda x: x.score, reverse=True)

        most_relevant = self.database[:int(sqrt(self.k))+1]

        most_relevants_path_weights: dict[str, float] = {}

        for checking in most_relevant:
            path = checking.chunk.path
            most_relevants_path_weights[path] = (
                1 + (1 / (sum(1 for chunk in self.database
                     if chunk.chunk.path == path) + 1)))

        for chunk in self.database:
            if chunk.chunk.path in most_relevants_path_weights:
                chunk.score *= most_relevants_path_weights[
                    chunk.chunk.path]

        most_relevants_parent_weights: dict[str, float] = {}

        for checking in [r for r in most_relevant if r.chunk.parent]:
            parent = checking.chunk.parent
            parent = cast(str, parent)
            most_relevants_parent_weights[parent] = (
                1 + (1 / (sum(1 for chunk in self.database
                     if chunk.chunk.parent == parent) + 1)))

        for chunk in self.database:
            if chunk.chunk.parent in most_relevants_parent_weights:
                chunk.score *= most_relevants_parent_weights[
                    chunk.chunk.parent]
            if (".class." in chunk.chunk.id and
                    ".method." not in chunk.chunk.id):
                class_name = chunk.chunk.id.split(".class.")[-1]
                if class_name in most_relevants_parent_weights:
                    chunk.score *= (
                        most_relevants_parent_weights[class_name] + 0.3)

        self.k_database = self.database[:self.k]

        min_relevance_score = (max(chunk.score for chunk in self.k_database)
                               * 0.001)
        self.k_database = [c for c in self.k_database
                           if c.score > min_relevance_score]

        self.k_database.sort(key=lambda x: x.score, reverse=True)

        return self.k_database

    def complex_split(self, text: str) -> dict[str, set[str]]:

        split_text: dict[str, set[str]] = {}

        for w in text.lower().split():
            w = w.replace(",", " ").replace(";", " ").replace(
                ":", " ").replace("!", " ").replace("?", " ").strip()
            split_text[w] = {w}
            if "." in w and "_" in w:
                split_text[w].update(w.replace(".", "_").split("_"))
                split_text[w].update(w.replace("_", ".").split("."))
            if "_" in w:
                split_text[w].update(w.split("_"))
            if "." in w:
                split_text[w].update(w.split("."))
            split_text[w].difference_update(
                {"", "the", "a", "an", "of", "to", "in", "on", "for"})

            if not split_text[w]:
                del split_text[w]

        return split_text

    def print(self, question: str | None = None) -> None:

        if question is None:
            raise ValueError("no question has been "
                             "passed by arg_inputs.")

        # json.dump([chunk.chunk.__dict__
        #            for chunk in self.k_database],
        #           search_file, indent=4)
        # for chunk in self.k_database:
        #     to_print = (f"{chunk.chunk.path} "
        #                 f"[{chunk.chunk.start_char}:"
        #                 f"{chunk.chunk.end_char}]")
        #     search_file.write(to_print + f"\tID: {chunk.chunk.id} - "
        #                       f"Score: {chunk.score}\n")
        #     print(to_print)

        retrieved_sources = MinimalSearchResults(
            question=question, retrieved_sources=[
                sr.chunk for sr in self.k_database])

        print("\n".join(
            [f"{chunk.path} [{chunk.start_char}:{chunk.end_char}]"
             for chunk in retrieved_sources.retrieved_sources]))
        print()

        try:

            with ((self.output_file_path).open("w") as search_file):
                json.dump(StudentSearchResults(
                    k=self.k, search_results=[
                        retrieved_sources]).to_dict(),
                        search_file, indent=4)

        except FileNotFoundError:
            print(f"Output file '{self.output_file_path}' not found. "
                  "Please create the file and try again.")


class FileSearcher():

    database: list[ChunkScorePair]
    k_database_list: list[MinimalSearchResults]
    output_file_path: Path

    # arg_inputs: InputHolder
    k: int
    # question: str | None

    searcher: StrSearcher

    vocab_text_int: dict[str, int]
    vocab_int_text: dict[int, str]
    all_questions: list[UnansweredQuestion]

    def __init__(self, ingest_database_path: Path, output_file_path: Path,
                 arg_inputs: InputHolder) -> None:

        # self.arg_inputs = arg_inputs
        self.k = arg_inputs.k

        self.output_file_path = output_file_path
        self.database = self._load_ingest_files(ingest_database_path)

        database_len = len(self.database)

        if not database_len:
            print("No database found. Please run the 'index' mode first.")
            raise FileNotFoundError("No database found. "
                                    "Please run the 'index' mode first.")

        self.get_questions_list()
        if not self.all_questions:
            print("No questions found. Please provide a valid questions file.")
            return

        self.searcher = StrSearcher(ingest_database_path, output_file_path,
                                    arg_inputs.k, None, self.database, False)

        self.k_database_list = []

        questions_dict_values: (list[UnansweredQuestion] |
                                tqdm[UnansweredQuestion]) = (
            self.all_questions
        )

        print("\nGathering Chunks for all questions")
        if len(questions_dict_values) * database_len > 1000:
            questions_dict_values = tqdm(questions_dict_values)

        for questions_dict in questions_dict_values:
            k_database = self.searcher.gen_k_database(
                database_len, questions_dict.question)
            self.k_database_list.append(
                MinimalSearchResults(
                    question_id=questions_dict.question_id,
                    question=questions_dict.question,
                    retrieved_sources=[x.chunk for x in k_database]
                ))

            # input("\n".join(f"Chunk ID: {chunk.chunk.id},"
            #                 f" Score: {chunk.score}"
            #                 for chunk in self.k_database_list[-1]))

        print()

        self.print()

    def get_questions_list(self) -> None:

        questions_dict_list = get_from_json_file(
            "data/datasets/UnansweredQuestions/"
            "dataset_code_public.json")["rag_questions"]

        self.all_questions = [UnansweredQuestion(**question_dict)
                              for question_dict in questions_dict_list]

    def _load_ingest_files(self, ingest_database_path: Path
                           ) -> list[ChunkScorePair]:

        database_ingest_out: list[ChunkScorePair] = []

        files: list[Path] | tqdm[Path] = list(ingest_database_path.rglob("*"))

        print(f"\nLoading Ingested Database from: {ingest_database_path}")
        if len(files) > 50:
            files = tqdm(files)

        for path in files:
            # print()
            # print(path)
            if path.is_dir():
                # print("skip", flush=True)
                continue
            elif path.is_file():
                if path.suffix.lower() != ".jpeg":
                    # print("skip", flush=True)
                    continue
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

        return database_ingest_out

    def complex_split(self, text: str) -> dict[str, set[str]]:

        split_text: dict[str, set[str]] = {}

        for w in text.lower().split():
            split_text[w] = {w}
            if "." in w and "_" in w:
                split_text[w].update(w.replace(".", "_").split("_"))
                split_text[w].update(w.replace("_", ".").split("."))
            if "_" in w:
                split_text[w].update(w.split("_"))
            if "." in w:
                split_text[w].update(w.split("."))
            split_text[w].difference_update(
                {"", "the", "a", "an", "of", "to", "in", "on", "for"})

            if not split_text[w]:
                del split_text[w]

        return split_text

    def print(self) -> None:

        return_list = StudentSearchResults(
            k=self.k, search_results=[
                sr for sr in self.k_database_list])
        try:

            with ((self.output_file_path).open("w") as search_file):
                json.dump(return_list.to_dict(), search_file, indent=4)

        except FileNotFoundError:
            print(f"Output file '{self.output_file_path}' not found. "
                  "Please create the file and try again.")
