from urllib.error import HTTPError

from ._download_pdf import download_pdf


def main() -> None:
    url = (
        "https://www.researchgate.net/profile/Eugenii-Vechtomov/publication/"
        "317175178_Abstraktnaa_algebra_Bazovyj_kurs_ucebnoe_posobie/links/"
        "5929420d458515e3d4683ffc/Abstraktnaa-algebra-Bazovyj-kurs-ucebnoe-posobie.pdf"
    )
    filename = "sidorovAlgebra.pdf"
    sha256 = "97bdc6c6cf1d95633efeff0bd6a92f8d90171a30aba1b211c3200b3f2a543618"
    try:
        download_pdf(url, filename, sha256)
    except HTTPError as error:
        if error.code != 403:
            raise
        download_pdf(
            "https://raw.githubusercontent.com/JktuJQ/Logos/"
            "1a6df47965e6781e4b60897350f9adb2e38522c5/data/books/sidorovAlgebra.pdf",
            filename,
            sha256,
        )


if __name__ == "__main__":
    main()
