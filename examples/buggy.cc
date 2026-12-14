// A file of classic C++ bugs. Run: cppbugs examples/ --explain
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <string>
#include <vector>

std::mutex mu;

void Process(std::vector<int>& values, int mode, char* name) {
  if (mode = 2) {  // assigns instead of comparing
    values.empty();  // meant clear()
  }

  std::remove(values.begin(), values.end(), 0);  // vector keeps its size

  std::lock_guard<std::mutex>(mu);  // unlocks immediately

  for (size_t i = 0; i < values.size(); ++i) {
    for (size_t j = 0; i < values.size(); ++j) {  // tests i, not j
      values[j] += 1;
    }
  }

  if ((mode & 4) == 0 || mode & 8 == 0) {  // == binds tighter than &
    printf(name);  // name may contain %s
  }

  char* copy = static_cast<char*>(malloc(strlen(name)));  // no room for '\0'
  strcpy(copy, name);
  memset(name, 0, sizeof(name));  // clears 8 bytes, not the buffer

  int* counts = new int[16];
  delete counts;  // must be delete[]

  try {
    values.at(100);
  } catch (std::exception e) {  // sliced copy
  }
}
